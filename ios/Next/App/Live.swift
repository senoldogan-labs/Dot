import DotEngine
import DotLook
import SwiftUI
import UIKit

// The N0 screens wired to the engine (wave N1-client, plan §14): the chat list, one chat's transcript, the helpers and
// background sheets, pairing. The chat itself is `ChatScreen.swift` (wave N2).

// MARK: Words

extension DotEngine.ToolCallMode {
    /// The mode picked in Settings › Appearance › Steps in chat. Until one is picked, developer mode shows the steps, a
    /// stretch of them as one line (item 4096), and a plain chat hides them.
    static func picked(_ raw: String?, developerMode: Bool) -> DotEngine.ToolCallMode {
        raw.flatMap { DotEngine.ToolCallMode(rawValue: $0) } ?? (developerMode ? .showAll : .hideAll)
    }

    var title: String {
        switch self {
        case .showAll: String(localized: "Show all", comment: "Tool calls setting: every tool call shows")
        case .hideSuccessful: String(localized: "Hide successful", comment: "Tool calls setting: only failed tool calls show")
        case .hideAll: String(localized: "Hide all", comment: "Tool calls setting: no tool call shows")
        case .zen: String(localized: "Zen", comment: "Tool calls setting: only final answers show")
        }
    }
}

/// The one status word of a chat row, by the fixed priority (plan §2): asks first, then a run's state.
func chatStatus(of row: ThreadRow) -> ChatStatus? {
    if row.asks > 0 { return .waitingOnYou }
    // A task of the chat at work (item 4244) is the chat at work, whatever its own run ended as; one that waits
    // for the owner is in the asks above.
    if (row.summary.workingTasks ?? 0) > 0 && !["queued", "running", "ending", "blocked"].contains(row.summary.latestStatus) {
        return .working
    }
    switch row.summary.latestStatus {
    case "blocked": return .waitingOnYou
    case "running", "ending": return .working
    case "queued": return .starting
    case "failed" where endedPartial(status: "failed", endReason: row.summary.latestEndReason):
        return row.summary.unread ? .partlyDone : nil
    case "failed" where endedUnverified(status: "failed", endReason: row.summary.latestEndReason):
        return row.summary.unread ? .notVerified : nil
    // The goal check's own trouble is no failure, nor news: the chat's answer finished (item 2981).
    case "failed" where endedCheckTrouble(status: "failed", endReason: row.summary.latestEndReason):
        return row.summary.unread ? .done : nil
    case "failed": return row.summary.unread ? .failed : nil
    case "done": return row.summary.unread ? .done : nil
    default: return nil
    }
}

/// A row's time: the clock today, the day otherwise.
func rowTime(_ seconds: Double, now: Date) -> String {
    let date: Date = Date(timeIntervalSince1970: seconds)
    if Calendar.current.isDate(date, inSameDayAs: now) { return clockWords(date, format: TimestampFormat.current(.standard), locale: .current) }
    return date.formatted(.dateTime.day().month(.abbreviated))
}

/// The quiet line under a chat's title, only when the picture is not live (plan §4.1 Freshness); transport and data
/// are told apart (R-f §3): a healthy stream never says "Reconnecting".
func freshnessLine(freshness: Freshness, transport: Transport, savedAt: Double?, workingAt: Double?, now: Date) -> String? {
    switch freshness {
    case .live: return nil
    case .deleted: return String(localized: "This chat was deleted", comment: "Chat subtitle: the chat was deleted")
    case .empty, .cached, .syncing:
        switch transport {
        case .offline:
            guard let savedAt else { return String(localized: "Offline", comment: "Chat subtitle: the phone has no link") }
            let ago: String = Date(timeIntervalSince1970: savedAt).formatted(.relative(presentation: .numeric))
            return String(localized: "Offline · saved \(ago)", comment: "Chat subtitle: no link; the argument says how long ago the copy was saved, e.g. '4 min ago'")
        case .reconnecting: return String(localized: "Reconnecting…", comment: "Chat subtitle: the link to the Mac broke and is being opened again")
        case .keyRefused: return String(localized: "This phone's key was refused", comment: "Chat subtitle: the Mac no longer takes this phone's key")
        case .daemonTooOld: return String(localized: "Update Dot on your Mac", comment: "Chat subtitle: the Mac runs a Dot too old for this app")
        case .notYourDot: return String(localized: "This address did not prove this phone's key", comment: "The saved address did not prove it holds this phone's key, so the key was not sent: moved, or this phone was removed on the Mac")
        case .connecting, .up:
            if let workingAt {
                let clock: String = clockWords(Date(timeIntervalSince1970: workingAt), format: TimestampFormat.current(.standard), locale: .current)
                return String(localized: "Was working at \(clock) · syncing…", comment: "Chat subtitle: a cached copy saved while a run worked; the argument is the clock time")
            }
            return String(localized: "Syncing…", comment: "Chat subtitle: the chat is being brought up to date")
        }
    }
}

@MainActor
func listStatus(_ model: AppModel) -> String? {
    switch model.transport {
    case .offline, .reconnecting: model.visibleLink?.words
    case .up, .connecting, .keyRefused, .daemonTooOld, .notYourDot:
        freshnessLine(freshness: model.list.freshness, transport: model.transport, savedAt: model.savedAt["list"], workingAt: nil, now: .now)
    }
}

/// The same transport status for the capsule and the chat list.
func linkLine(transport: Transport, lastContact: Double?) -> LinkLine? {
    switch transport {
    case .offline, .reconnecting: LinkLine(lastContact: lastContact)
    case .keyRefused, .daemonTooOld, .notYourDot, .connecting, .up: nil
    }
}

/// How long a link problem lasts before the capsule says it: a reconnection that mends within it shows nowhere.
let linkLineDelay: Duration = .seconds(5)

/// Home's one quiet line while the Mac is out of reach (item 3593), and whether Home's failure banner shows
/// beside it: the two never pile up, and one of them always says why the home cannot be read fresh.
struct HomeLinkLine: Equatable {
    /// The line's words, `nil` when it stands back.
    let words: String?
    /// Whether the failure banner shows; it stands back only while the line takes its place.
    let bannerShows: Bool
}

/// The pure rule (item 3593): what is unreachable, what still works and one next step, above the filter words in
/// every filter state. With no failure it follows `visibleLink`, so it waits out `linkLineDelay` and goes at once
/// when the link is back. While the transport is offline or reconnecting and the failure is `.unreachable` (or
/// `.notDotsAnswer`), the failed read is proof enough, so the line takes the banner's place at once and the banner
/// stands back; the line keeps the banner's Try again, and Diagnose stays in Settings › Devices. Any other failure
/// (a refused key, a server error) keeps the banner, and the line stands back.
func homeLinkLine(transport: Transport, visibleLink: LinkLine?, lastContact: Double?, failure: SettingsFailure?) -> HomeLinkLine {
    let outOfReach: Bool
    switch transport {
    case .offline, .reconnecting: outOfReach = true
    case .up, .connecting, .keyRefused, .daemonTooOld, .notYourDot: outOfReach = false
    }
    guard outOfReach else { return HomeLinkLine(words: nil, bannerShows: failure != nil) }
    let link: LinkLine?
    switch failure {
    case .unreachable, .notDotsAnswer:
        link = visibleLink ?? LinkLine(lastContact: lastContact)
    case .keyRefused, .notForAPhone, .daemonTooOld, .unreadable, .notYourDot, .faceNotTrusted, .other:
        return HomeLinkLine(words: nil, bannerShows: true)
    case nil:
        link = visibleLink
    }
    guard let link else { return HomeLinkLine(words: nil, bannerShows: false) }
    let words: String = link.words + ". " + String(
        localized: "Saved chats open, and what you write waits here. Check that your Mac is awake and Dot is running.",
        comment: "Home, while the Mac is unreachable: what still works and the one next step, after the unreachable words")
    return HomeLinkLine(words: words, bannerShows: false)
}

/// Whether a line under the message says something of `delivery` that the ticks in its bubble do not (item 3801). Pure.
func saysMore(_ delivery: Delivery) -> Bool {
    switch delivery {
    case .offline, .queued, .held, .rejected: true
    case .sending, .sentToRun, .readsAfterStep, .seen, .delivered: false
    }
}

/// Where an owner's message stands, in words (plan §13 B3).
func deliveryWords(_ delivery: Delivery) -> String {
    switch delivery {
    case .offline: String(localized: "Waiting for the link", comment: "Under an owner's message: it is kept and goes when the phone is online")
    case .sending: String(localized: "Pending", comment: "Under an owner's message: it is going to the Mac and not taken yet (item 1927)")
    case .queued(let position):
        String(localized: "Queued · \(position) · starts after this task", comment: "Under an owner's message: its place in the chat's queue")
    case .held(let position): String(localized: "Queued · \(position) · the queue is held", comment: "Under an owner's message: its place in a held queue")
    case .sentToRun: String(localized: "Sent to the running task", comment: "Under an owner's message: handed to the run at work")
    case .readsAfterStep:
        String(localized: "Delivered · Dot reads it after this step", comment: "Under an owner's message: handed over while a tool of the run is still open")
    case .seen:
        String(localized: "Seen", comment: "VoiceOver, an owner's message: the task read it (items 2947 and 3801); its two ticks turn blue")
    case .delivered: String(localized: "Sent", comment: "Under an owner's message: the Mac took it")
    case .rejected(let failure): failureWords(failure)
    }
}

func failureWords(_ failure: OutboxItem.Failure) -> String {
    switch failure {
    case .refused(_, let detail) where !detail.isEmpty:
        String(localized: "Not sent: \(detail)", comment: "Under an owner's message the Mac refused; the argument is the Mac's own words")
    case .refused: String(localized: "Not sent: the Mac refused it", comment: "Under an owner's message the Mac refused without a reason")
    case .runEnded: String(localized: "Not sent: the task had ended", comment: "Under a message meant for a run that ended before it arrived")
    case .tooOld: String(localized: "Delivery is uncertain. Check your chat before sending again.", comment: "Under an older message whose first send may have reached the Mac")
    case .unreadable: String(localized: "Not sent: the Mac's answer could not be read", comment: "Under an owner's message whose answer was unreadable")
    case .attachmentMissing: String(localized: "Not sent: an attachment could not be read on this phone", comment: "Under a message whose attachment is gone")
    case .uploadCancelled: String(localized: "Upload cancelled", comment: "Under a message after the owner stops its attachment upload")
    case .heldByStop: String(localized: "Not sent: you pressed Stop first", comment: "Under a message that was still on the phone when the owner stopped its chat's work")
    case .macDiskFull:
        String(localized: "Not sent: your Mac's disk is nearly full. Free some space, then try again.", comment: "Under an owner's message the Mac refused because its disk is below the free-space floor (item 2108)")
    case .deliveryUnconfirmed:
        String(localized: "Could not confirm this message was sent", comment: "Under a message whose sending the Mac could not confirm")
    case .noAnswer: String(localized: "Not sent: your Mac did not answer", comment: "Under an owner's message that got no answer after several tries while online (item 2108)")
    case .photoMissing: String(localized: "Not sent: a photo of it could not be read on this phone", comment: "Under an owner's message whose photo file is gone")
    }
}

/// What the owner did in a chat and the Mac did not take, with why (item 3639).
func refusedDoingWords(_ doing: RefusedDoing) -> String {
    let why: String =
        switch doing.failure {
        case .refused(_, let detail) where !detail.isEmpty: detail
        case .noAnswer: String(localized: "your Mac did not answer", comment: "Why something the owner did was not taken; ends a sentence")
        case .heldByStop: String(localized: "you pressed Stop first", comment: "Why something the owner did was not taken; ends a sentence")
        case .macDiskFull: String(localized: "your Mac's disk is nearly full", comment: "Why something the owner did was not taken; ends a sentence")
        default: String(localized: "your Mac refused it", comment: "Why something the owner did was not taken; ends a sentence")
        }
    if doing.keptInQueue != nil {
        return String(localized: "Still in the queue: \(why)", comment: "Toast: the Mac did not take a queued message out; the argument is why")
    }
    return String(localized: "That did not go through: \(why)", comment: "Toast: the Mac did not take a stop, a reaction or a change of the queue; the argument is why")
}

/// Why Show in chat found no message for its file (item 4199): an earlier page could not be read, or the history was read
/// and the message is not in it.
func showInChatMissWords(unread: Bool) -> String {
    unread
        ? String(localized: "Earlier messages could not be read. Try again once your Mac is reachable.", comment: "Gallery: an earlier page of the chat could not be read, so the file's message was not looked for to the end")
        : String(localized: "That message is no longer available.", comment: "Gallery: the original message could not be opened")
}

/// A helper's state word from its run's status.
func helperState(_ status: String) -> HelperState {
    helperPhase(status)
}

// MARK: The chat list

/// A share for a new chat has no server chat to open if its first answer was lost.
struct PendingChatRow: View {
    let pending: PendingMessage
    let retry: (String) -> Void
    let dismiss: (String) async -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(pending.text).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text).lineLimit(2)
            Text(deliveryWords(pending.delivery)).textRole(.footnote).foregroundStyle(Tone.secondary)
                .accessibilityIdentifier("owner.delivery")
            // Any refused new chat (item 3607) offers Try again and Discard here, as in its chat.
            if case .rejected = pending.delivery {
                // The two stand one over the other, so each takes its 44 pt in the layout: laid over the words' room
                // alone, one's target would cover the other's (item 3895).
                Button { retry(pending.key) } label: {
                    Text(String(localized: "Try again", comment: "Under a refused message: sends it again")).textRole(.label)
                        .frame(minWidth: Metric.hit, minHeight: Metric.hit, alignment: .leading)
                        .contentShape(Rectangle())
                }
                .accessibilityIdentifier("owner.retry.\(pending.key)")
                Menu {
                    Button(String(localized: "Discard", comment: "Outbox: discards only this local copy"), role: .destructive) { Task { await dismiss(pending.key) } }
                        .accessibilityIdentifier("owner.discard.\(pending.key)")
                } label: {
                    Text(String(localized: "Dismiss", comment: "Outbox: opens the option to discard an uncertain local message")).textRole(.label)
                        .frame(minWidth: Metric.hit, minHeight: Metric.hit, alignment: .leading)
                        .contentShape(Rectangle())
                }
                .accessibilityIdentifier("owner.dismiss.\(pending.key)")
            }
        }
        .buttonStyle(.borderless)
        .accessibilityElement(children: .contain)
    }
}

/// Which chats a list shows: all of them, or one bot's (Dot's own, `agent` nil, or an agent's), as a bot's profile will
/// (PLAN §27).
enum ChatListScope: Equatable, Sendable {
    case all
    case bot(agent: String?)
    /// A bot's chats as the home counts them now (`bots(...)`: Dot's are every chat no known agent wears, a team's
    /// among them), read from the bots each time, so a chat made or deleted meanwhile is there or gone
    /// (item 1965: the ids taken when the page opened went stale); `agent` is the bot's agent (`nil`: Dot).
    case botChats(bot: String, agent: String?)
    /// A group chat's chats as the home counts them now (`groups(...)`), read each time like a bot's (item 2983).
    case groupChats(team: String)

    /// Whether the scope holds `row`, with the bots and the group chats as they stand (pure).
    func holds(_ row: ThreadRow, bots: [Bot], groups: [GroupChat] = []) -> Bool {
        switch self {
        case .all: true
        case .bot(let agent): row.summary.actorId == agent
        case .botChats(let bot, _): bots.first { $0.id == bot }?.chats.contains { $0.summary.id == row.summary.id } ?? false
        case .groupChats(let team): groups.first { $0.id == team }?.chats.contains { $0.summary.id == row.summary.id } ?? false
        }
    }

    /// Whose face a row wears (item 4323): the bot's or the group's whose list it is, and in the whole list a group's
    /// where its team leads the chat; `nil` there says that the chat's own actor does.
    func owner(of row: ThreadRow, groups: [GroupChat]) -> String? {
        switch self {
        case .all: groups.first { $0.id == row.summary.actorId }?.id
        case .bot(let agent): agent ?? dotAgentId
        case .botChats(let bot, _): bot
        case .groupChats(let team): team
        }
    }

    /// The agent whose chats the list holds (`nil`: Dot's, or every chat).
    var agent: String? {
        switch self {
        case .all: nil
        case .bot(let agent), .botChats(_, let agent): agent
        case .groupChats: nil
        }
    }
}

/// Whether a chat matches a search's words, by its title or its last line: the one match the list and Hidden share.
func chatMatches(_ row: ThreadRow, _ words: String) -> Bool {
    row.summary.title.localizedStandardContains(words) || row.summary.lastMessage.localizedStandardContains(words)
}

/// What stands at a chats list's end (item 3583, pure): the Hidden row and its count, Show more chats while the Mac
/// may hold older ones, or the note at the most it answers. A search keeps both: Hidden counts its matches alone, and
/// Show more reads older chats the search has not seen. Select mode shows none of them.
struct ChatListFooter: Equatable {
    let hiddenCount: Int?
    let showsMoreChats: Bool
    let showsCapNote: Bool
}

func chatListFooter(query: String, hidden: Int, hiddenMatches: Int, shown: Int, limit: Int, selecting: Bool) -> ChatListFooter {
    guard !selecting else { return ChatListFooter(hiddenCount: nil, showsMoreChats: false, showsCapNote: false) }
    let searching: Bool = !query.trimmingCharacters(in: .whitespaces).isEmpty
    let count: Int = searching ? hiddenMatches : hidden
    return ChatListFooter(
        hiddenCount: count > 0 ? count : nil,
        showsMoreChats: ChatListWindow.mayHaveMore(shown: shown, limit: limit),
        showsCapNote: shown >= ChatListWindow.most && limit == ChatListWindow.most)
}

/// Shared by a chat in its list and by its branch on Home. The list owns the prompts and Undo
/// so they survive even when the row disappears.
@MainActor
struct ChatRowActions: DynamicProperty {
    @Environment(AppModel.self) private var model: AppModel
    @State private var renaming: ThreadRow?
    @State private var newTitle: String = ""
    @State private var deleting: ThreadRow?
    @AppStorage(PrefKey.confirmDelete) private var confirmDelete: Bool = true
    @State private var marking: Set<String> = []
    /// What the daemon refused to delete, said once; a chat just hidden, with its Undo.
    @State private var toast: ToastMessage?
    /// The chat each Hidden toast brings back on its Undo (item 2465).
    @State private var undoHides: [UUID: String] = [:]

    func presenting<Content: View>(_ content: Content) -> some View {
        content
        .alert(String(localized: "Rename", comment: "Context menu of a chat"), isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })) {
            TextField(String(localized: "Name", comment: "Rename alert: the field of the chat's new name"), text: $newTitle)
            Button(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), role: .cancel) { renaming = nil }
            Button(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits")) {
                if let row = renaming, !newTitle.trimmingCharacters(in: .whitespaces).isEmpty {
                    model.perform(.rename(thread: row.summary.id, title: newTitle))
                }
                renaming = nil
            }
        }
        .confirmationDialog(
            String(localized: "Delete this chat with everything it holds?", comment: "Confirmation of deleting a chat"),
            isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible
        ) {
            Button(String(localized: "Delete", comment: "Confirmation button that deletes a chat"), role: .destructive) {
                if let row = deleting { model.perform(.delete(thread: row.summary.id)) }
                deleting = nil
            }
        }
        .toastHost($toast, seconds: 5) { message in
            if let thread = undoHides.removeValue(forKey: message.id) { model.perform(.hide(thread: thread, hidden: false)) }
        }
        .onChange(of: model.refusedDeletes) { _, refused in
            guard let detail = refused.values.first else { return }
            // The Mac deletes the chats sent together all or none (item 1964): one at work keeps them all.
            let words: String =
                refused.count == 1
                ? String(localized: "The chat was not deleted: \(detail)", comment: "Toast: the Mac refused to delete a chat; the argument is its words")
                : String(localized: "None of the \(refused.count) chats was deleted: \(detail)", comment: "Toast: the Mac refused to delete chats sent together; the arguments are how many and its words")
            toast = ToastMessage(
                id: UUID(), text: words,
                systemImage: "exclamationmark.triangle", actionTitle: nil)
            model.forgetRefusedDeletes()
        }
    }

    @ViewBuilder func menu(_ row: ThreadRow, hiddenNotice: String, select: @escaping () -> Void) -> some View {
        readMark(row).disabled(marking.contains(row.summary.id))
        Button {
            newTitle = row.summary.title
            renaming = row
        } label: { AppMenuLabel(String(localized: "Rename", comment: "Context menu of a chat"), systemImage: "pencil") }
        copyLink(row)
        Button {
            model.perform(.pin(thread: row.summary.id, pinned: row.summary.pinnedAt == nil))
        } label: { AppMenuLabel(row.summary.pinnedAt != nil ? String(localized: "Unpin", comment: "Swipe and context action on a pinned chat") : String(localized: "Pin", comment: "Swipe and context action: keeps a chat at the top"), systemImage: row.summary.pinnedAt != nil ? "pin.slash" : "pin") }
        Button { select() } label: { AppMenuLabel(String(localized: "Select", comment: "Chat list toolbar: checks chats to act on several"), systemImage: "checkmark.circle") }
        Button { hide(row, notice: hiddenNotice) } label: { AppMenuLabel(String(localized: "Hide", comment: "Swipe and context action: hides a chat or a bot from the list"), systemImage: "eye.slash") }
        Button(role: .destructive) { askOrDelete(row) } label: { AppMenuLabel(String(localized: "Delete…", comment: "Context menu of a chat: asks before deleting"), systemImage: "trash") }
    }

    /// Deletes at once when the owner turned the confirmation off (Settings › General › Confirmations).
    private func askOrDelete(_ row: ThreadRow) {
        if confirmDelete { deleting = row } else { model.perform(.delete(thread: row.summary.id)) }
    }

    /// Hides the chat (item 2465): a flag on the Mac, nothing of it goes; the toast's Undo brings it back.
    func hide(_ row: ThreadRow, notice: String) {
        model.perform(.hide(thread: row.summary.id, hidden: true))
        let message: ToastMessage = ToastMessage(
            id: UUID(), text: notice,
            systemImage: "eye.slash", actionTitle: String(localized: "Undo", comment: "Toast action: takes back what was just done"))
        undoHides = [message.id: row.summary.id]
        toast = message
    }

    @ViewBuilder private func readMark(_ row: ThreadRow) -> some View {
        if let mark = chatReadMark(row.summary) {
            switch mark {
            case .read:
                Button(String(localized: "Mark as read", comment: "Chat menu: marks this chat and its unread tasks read"), pen: "envelope.open") { markChat(row.summary.id, mark) }
            case .unread:
                Button(String(localized: "Mark as unread", comment: "Chat menu: marks this chat unread"), pen: "envelope.badge") { markChat(row.summary.id, mark) }
            }
        }
    }

    private func markChat(_ id: String, _ mark: ChatReadMark) {
        guard marking.insert(id).inserted else { return }
        Task {
            defer { marking.remove(id) }
            let failure: SettingsFailure
            if let engine = model.engine {
                do throws(DaemonRequestError) {
                    try await engine.supervisor.applyChatReadMark(mark)
                    return
                } catch {
                    failure = settingsFailure(error)
                }
            } else {
                failure = .unreachable
            }
            toast = ToastMessage(id: UUID(), text: failureWords(failure), systemImage: "exclamationmark.triangle", actionTitle: nil)
        }
    }

    /// Copy link (item 3450): this app's own link to the chat (`dotnext://run/<id>`), on the pasteboard. No run a
    /// link may carry, no item.
    @ViewBuilder private func copyLink(_ row: ThreadRow) -> some View {
        if let link: URL = PhoneRunLink.url(forRun: row.summary.latestRunId) {
            Button(String(localized: "Copy link", comment: "Chat menu: copies the link that opens this chat"), pen: "link") {
                UIPasteboard.general.string = link.absoluteString
                toast = ToastMessage(
                    id: UUID(), text: String(localized: "Link copied", comment: "Toast: the chat's link is on the pasteboard"),
                    systemImage: "checkmark.circle", actionTitle: nil)
            }
            .accessibilityIdentifier("chats.copyLink")
        }
    }
}

/// A list of chats, self-contained so it can stand in a tab or in a bot's profile (PLAN §23, §27): the Pinned and
/// Needs you heads on top, then the other chats flowing with no head, and Dot's own work last (item 3519); search;
/// swipes and a context menu per row; Select mode with Pin and Delete for several chats at once. No New chat
/// (item 2609): a bot has one chat, which Start fresh in its menu leaves. `selection` is the chat open beside it.
/// In a sheet whose chrome already titles it "Chats" the list adds no title of its own (`showsTitle`, item 3519).
struct ChatListView: View {
    let scope: ChatListScope
    @Binding var selection: String?
    var showsTitle: Bool = true
    /// The search the list opens on (the `n2-chats-end` scene, item 3583); empty in the app.
    var startsSearch: String = ""
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.clearNestedPushes) private var clearPushes: Bool
    @State private var query: String = ""
    var actions = ChatRowActions()
    private var hiddenNotice: String { String(localized: "Chat hidden. It is under Hidden at the end of the list.", comment: "Toast: a chat was hidden from the list") }
    var initiallyPicked: String?
    @State private var startedSelection: Bool = false
    /// Select mode (Select in the bar, or Select on a row's menu): rows take a check, the bottom bar acts on them.
    @State private var selecting: Bool = false
    @State private var picked: Set<String> = []
    @State private var deletingPicked: Bool = false
    /// The Hidden list, pushed from its row at the list's foot (item 2465), with the search it was opened under
    /// (item 3583: a search's Hidden row opens its matches alone; no search opens every hidden chat).
    @State private var showsHidden: Bool = false
    @State private var hiddenQuery: String = ""
    /// The system's search field floats over the list's foot and does not inset the rows: the list keeps this much room
    /// under its last row, growing with the text, so that every chat can be scrolled clear of it (item 4151).
    @ScaledMetric(relativeTo: .body) private var searchFoot: CGFloat = 56

    var body: some View {
        actions.presenting(list)
        .confirmationDialog(
            pickedDeleteTitle, isPresented: $deletingPicked, titleVisibility: .visible
        ) {
            Button(String(localized: "Delete", comment: "Confirmation button that deletes a chat"), role: .destructive) { deletePicked() }
                .accessibilityIdentifier("chats.confirmDelete")
        } message: {
            if pickedRows.contains(where: isWorking) {
                Text(String(localized: "Chats with a task at work or waiting on you are kept; stop or answer them first.", comment: "Bulk delete confirmation: chats at work or waiting on the owner are not deleted"))
            }
        }
        .navigationDestination(isPresented: $showsHidden) { 
            HiddenChatsList(scope: scope, query: hiddenQuery).textArea(.list).pushedPageChrome(clearPushes)
        }
        .onAppear {
            if query.isEmpty { query = startsSearch }
            if !startedSelection, let initiallyPicked, let row = rows.first(where: { $0.summary.id == initiallyPicked }) {
                beginSelecting(with: row)
                startedSelection = true
            }
        }
        .onChange(of: selection) { _, thread in
            if let thread { Task { await model.engine?.supervisor.pickedChat(thread) } }
        }
    }

    /// The checked chats the list shows now: a check hidden by the search or gone from the list is not acted on.
    private var pickedRows: [ThreadRow] { rows.filter { picked.contains($0.summary.id) } }

    private var pickedDeleteTitle: String {
        let count: Int = pickedRows.filter { !isWorking($0) }.count
        return String(localized: "Delete \(count) chats with everything they hold?", comment: "Confirmation of deleting the selected chats; the argument is how many")
    }

    /// A chat the daemon refuses to delete (409): its newest run queued, running, waiting on the owner or ending
    /// (`WORKING_STATUSES`). A helper still at work is not in the row; its refusal comes back as a toast.
    private func isWorking(_ row: ThreadRow) -> Bool {
        chatHoldsWork(row)
    }

    private func deletePicked() {
        // One request for every chat, which the list hides at once and shows again if the Mac refuses (item 1964).
        let threads: [String] = pickedRows.filter { !isWorking($0) }.map(\.summary.id)
        if !threads.isEmpty { model.perform(.deleteChats(threads: threads)) }
        if let open = selection, picked.contains(open) { selection = nil }
        endSelecting()
    }

    /// Pins every selected chat, or unpins them when all of them are pinned already.
    private func pinPicked() {
        let pin: Bool = !pickedRows.allSatisfy { $0.summary.pinnedAt != nil }
        for row in pickedRows where (row.summary.pinnedAt != nil) != pin { model.perform(.pin(thread: row.summary.id, pinned: pin)) }
        endSelecting()
    }

    /// Starts select mode, or adds the row to the checks already made.
    private func beginSelecting(with row: ThreadRow?) {
        if let row { picked.insert(row.summary.id) }
        selecting = true
    }

    private func endSelecting() {
        selecting = false
        picked = []
    }

    /// The chats the owner hid, which the list's Hidden row opens (item 2465); one that waits on them stays in the list.
    private var hiddenRows: [ThreadRow] {
        let bots: [Bot] = model.bots
        let groups: [GroupChat] = model.groups
        let pending: [String: Bool] = model.hidesOnTheirWay
        return model.list.ordered.filter { scope.holds($0, bots: bots, groups: groups) && standsHidden($0, pending: pending) }
    }

    private var rows: [ThreadRow] {
        let words: String = query.trimmingCharacters(in: .whitespaces)
        let bots: [Bot] = model.bots
        let groups: [GroupChat] = model.groups
        let pending: [String: Bool] = model.hidesOnTheirWay
        let all: [ThreadRow] = model.list.ordered.filter { scope.holds($0, bots: bots, groups: groups) && !standsHidden($0, pending: pending) }
        guard !words.isEmpty else { return all }
        return all.filter { chatMatches($0, words) }
    }

    /// The list's end as it stands now (`chatListFooter`): Hidden, Show more chats, or the cap's note.
    private var footer: ChatListFooter {
        let words: String = query.trimmingCharacters(in: .whitespaces)
        let hidden: [ThreadRow] = hiddenRows
        return chatListFooter(
            query: words, hidden: hidden.count,
            hiddenMatches: words.isEmpty ? 0 : hidden.filter { chatMatches($0, words) }.count,
            shown: model.list.rows.count, limit: model.chatLimit, selecting: selecting)
    }

    private var list: some View {
        // In select mode a tap checks a row and opens nothing.
        List(selection: selecting ? .constant(nil) : $selection) {
            if model.reset != nil {
                Notice(tone: .info, message: resetWords, dismiss: { model.resetSeen() })
                    .listRowBackground(Tone.ground)
                    .listRowSeparator(.hidden)
                    .listRowInsets(EdgeInsets(top: Space.s, leading: Space.gutter, bottom: Space.s, trailing: Space.gutter))
                    .accessibilityIdentifier("reset-notice")
            }
            if let line = listLine {
                Text(line).textRole(.footnote).foregroundStyle(Tone.secondary).listRowBackground(Tone.ground)
                    .accessibilityIdentifier("chats.link")
            }
            ForEach(model.pendingChats) { pending in
                PendingChatRow(pending: pending, retry: model.retry, dismiss: model.release)
                    .listRowBackground(Tone.ground)
            }
            let grouped: ChatListSections = chatListSections(rows, groups: Set(model.groups.map(\.id)))
            section(String(localized: "Pinned", comment: "Chat list section: the chats the owner pinned, on top"), grouped.pinned, key: "pinned", identifier: "chats.section.pinned")
            section(String(localized: "Needs you", comment: "Chat list section: chats that wait for the owner"), grouped.needsYou, key: "needsYou", identifier: "chats.section.needsYou")
            // What works and the rest flow together with no head (item 3519): a head stands only where it acts.
            section(nil, grouped.working + grouped.recent, key: "recent", identifier: nil)
            section(String(localized: "Dot's own work", comment: "Chat list section: the chats of Dot's schedules, initiative and code reviews"), grouped.dotsWork, key: "dotsWork", identifier: "chats.section.dotsWork")
            // The list's end (items 2465, 2983, 3583): Hidden, then Show more chats or the cap's note, in a search too.
            if let hidden: Int = footer.hiddenCount {
                Button {
                    hiddenQuery = query.trimmingCharacters(in: .whitespaces)
                    showsHidden = true
                } label: {
                    HiddenRowLabel(count: hidden, face: 32, spacing: Space.s)
                }
                .buttonStyle(.plain)
                .listRowBackground(Tone.ground)
                .listRowSeparator(.hidden)
                .listRowInsets(EdgeInsets(top: Space.s, leading: Space.gutter, bottom: Space.s, trailing: Space.gutter))
                .accessibilityIdentifier("chats.hidden")
            }
            if footer.showsMoreChats || footer.showsCapNote { ChatListEnd(footer: footer, prefix: "chats") }
        }
        .listStyle(.plain)
        .focusEffectDisabled()
        .pageGround()
        .contentMargins(.bottom, searchFoot, for: .scrollContent)
        // The rows fade before they reach the field, whose glass let their words stand among its own (item 4159).
        .overlay(alignment: .bottom) { FootFade(ground: Tone.ground).frame(height: searchFoot + FootFade.rise) }
        .overlay {
            // No empty state over a foot that acts: a search's hidden matches, or older chats still to read (item 3583).
            if rows.isEmpty && !query.isEmpty && footer.hiddenCount == nil && !footer.showsMoreChats {
                SearchEmptyState(query: query)
            } else if rows.isEmpty, model.list.freshness == .live, footer.hiddenCount == nil, !footer.showsMoreChats {
                EmptyState(
                    title: String(localized: "Nothing here yet", comment: "Chat list empty state title"), systemImage: "bubble.left.and.bubble.right",
                    detail: String(localized: "Your first chat with Dot will show up here.", comment: "Chat list empty state detail"), actionTitle: nil,
                    action: {})
            } else if rows.isEmpty, model.list.freshness == .empty, model.transport == .connecting {
                LoadingState(message: String(localized: "Reaching your Mac…", comment: "Chat list while the first list read is under way"))
            }
        }
        .modifier(ChatListTitle(shows: showsTitle))
        .searchable(text: $query, prompt: String(localized: "Search chats", comment: "Placeholder of the chat list's search field"))
        .toolbar { listToolbar }
        .toolbar(selecting ? .hidden : .automatic, for: .tabBar)
        .animation(.default, value: selecting)
    }

    @ToolbarContentBuilder private var listToolbar: some ToolbarContent {
        if selecting {
            // Every list action sits on the trailing edge: a sheet's ✕ is leading and stands alone there (item 3518).
            ToolbarItem(placement: .topBarTrailing) {
                let all: Bool = !rows.isEmpty && pickedRows.count == rows.count
                Button(all ? String(localized: "Deselect all", comment: "Chat list select mode: clears the checks") : String(localized: "Select all", comment: "Chat list select mode: checks every chat shown")) {
                    picked = all ? [] : Set(rows.map(\.summary.id))
                }
                .accessibilityIdentifier("chats.selectAll")
            }
            ToolbarItem(placement: .topBarTrailing) {
                // The system's ✓ of a confirm role: select mode ends, nothing else changes.
                Button(role: .confirm) { endSelecting() }
                    .accessibilityIdentifier("chats.doneSelecting")
            }
            ToolbarItemGroup(placement: .bottomBar) {
                let allPinned: Bool = !pickedRows.isEmpty && pickedRows.allSatisfy { $0.summary.pinnedAt != nil }
                Button { pinPicked() } label: { AppLabel(allPinned ? String(localized: "Unpin", comment: "Swipe and context action on a pinned chat") : String(localized: "Pin", comment: "Swipe and context action: keeps a chat at the top"), systemImage: allPinned ? "pin.slash" : "pin", textStyle: .body) }
                    .disabled(pickedRows.isEmpty)
                    .accessibilityIdentifier("chats.pinPicked")
                Spacer()
                Text(String(localized: "\(pickedRows.count) selected", comment: "Chat list select mode: how many chats are checked")).textRole(.footnote).foregroundStyle(Tone.secondary)
                    .accessibilityIdentifier("chats.pickedCount")
                Spacer()
                Button(role: .destructive) { deletingPicked = true } label: { AppLabel(String(localized: "Delete…", comment: "Context menu of a chat: asks before deleting"), systemImage: "trash", textStyle: .body) }
                    .tint(Tone.failure)
                    .disabled(pickedRows.allSatisfy(isWorking))
                    .accessibilityIdentifier("chats.deletePicked")
            }
        } else {
            ToolbarItem(placement: .topBarTrailing) {
                Button(String(localized: "Select", comment: "Chat list toolbar: checks chats to act on several")) { beginSelecting(with: nil) }
                    .disabled(rows.isEmpty)
                    .accessibilityIdentifier("chats.select")
            }
        }
    }

    /// What the reset's notice says; where the unsent words went while the new chat's draft holds them.
    private var resetWords: String {
        var lines: [String] = [String(localized: "Your Mac's Dot was reset; the old chats are gone from this phone.", comment: "Chat list notice: the Mac's Dot was reset and its old chats left the phone")]
        if !model.draft(of: AppModel.newChatDraft).isEmpty {
            lines.append(String(localized: "Your unsent words wait in New chat.", comment: "Chat list notice after a reset: the words that were not sent are the new chat's draft"))
        }
        if model.reset?.photosLeft == true {
            lines.append(String(localized: "Attachments of unsent messages were not kept.", comment: "Chat list notice after a reset: the attachments of the messages that were not sent are gone"))
        }
        return lines.joined(separator: " ")
    }

    /// A row, with its check in select mode (a tap checks it there and opens nothing).
    @ViewBuilder private func selectableRow(_ row: ThreadRow) -> some View {
        if selecting {
            let on: Bool = picked.contains(row.summary.id)
            Button {
                if on { picked.remove(row.summary.id) } else { picked.insert(row.summary.id) }
            } label: {
                HStack(spacing: Space.s) {
                    Image(pen: on ? "checkmark.circle.fill" : "circle").font(.system(.title3, weight: .regular))
                        .foregroundStyle(on ? Tone.text : Tone.tertiary)
                        .accessibilityHidden(true)
                    ChatRow(chat: rowModel(row))
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .haptic(.selection, trigger: on)
            .accessibilityAddTraits(on ? [.isSelected] : [])
            .accessibilityIdentifier("chats.row." + row.summary.id)
        } else {
            ChatRow(chat: rowModel(row)).accessibilityIdentifier("chats.row." + row.summary.id)
        }
    }

    private func rowModel(_ row: ThreadRow) -> ChatRowModel { listRowModel(row, scope: scope, model: model) }

    /// The list's own line when it is not live (transport apart from freshness).
    private var listLine: String? {
        listStatus(model)
    }

    /// One section of the chats list (item 3572): its rows behind a cap of three while closed, with a quiet "Show more
    /// (N)" row under them and "Show less" when open, remembered for this section on this phone (`FoldedRows`). Rows
    /// at work, waiting on the owner or unread count first and never fold; Select and a search show every row, as the
    /// web sidebar opens its sections then. `key` names the section for the stored choice and the button's identifier.
    @ViewBuilder private func section(_ title: String?, _ rows: [ThreadRow], key: String, identifier: String?) -> some View {
        if !rows.isEmpty {
            Section {
                FoldedRows(
                    section: "chats." + key, items: rows, id: \.summary.id,
                    kept: { row in rowState(row) != .rest || row.summary.hasUnread || row.asks > 0 },
                    current: { selection == $0.summary.id },
                    showsAll: selecting || !query.trimmingCharacters(in: .whitespaces).isEmpty
                ) { row in
                    selectableRow(row)
                        .tag(row.summary.id)
                        .listRowBackground(selection == row.summary.id ? Tone.nested : Tone.ground)
                        .focusEffectDisabled()
                        .listRowInsets(EdgeInsets(top: Space.xxs, leading: Space.gutter, bottom: Space.xxs, trailing: Space.gutter))
                        // In select mode a row only takes its check: no swipe, no menu.
                        .swipeActions(edge: .leading) {
                            if !selecting {
                                Button {
                                    model.perform(.pin(thread: row.summary.id, pinned: row.summary.pinnedAt == nil))
                                } label: { AppMenuLabel(row.summary.pinnedAt != nil ? String(localized: "Unpin", comment: "Swipe and context action on a pinned chat") : String(localized: "Pin", comment: "Swipe and context action: keeps a chat at the top"), systemImage: row.summary.pinnedAt != nil ? "pin.slash" : "pin") }
                                .tint(Tone.glyph)
                            }
                        }
                        // A swipe hides the chat (item 2465): Delete stays in the menu, with its confirmation.
                        .swipeActions(edge: .trailing) {
                            if !selecting {
                                Button { actions.hide(row, notice: hiddenNotice) } label: { AppMenuLabel(String(localized: "Hide", comment: "Swipe and context action: hides a chat or a bot from the list"), systemImage: "eye.slash") }
                                    .tint(Tone.glyph)
                            }
                        }
                        .contextMenu {
                            if !selecting {
                                actions.menu(row, hiddenNotice: hiddenNotice) { beginSelecting(with: row) }
                            }
                        }
                }
                // Rows, and the fold's own, are told apart by their air, as Home's are (item 3967).
                .listRowSeparator(.hidden)
            } header: {
                if let title, let identifier {
                    Text(title).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.secondary).accessibilityIdentifier(identifier)
                }
            }
        }
    }
}

/// The row at a list's foot that opens what the owner hid (item 2465): "Hidden (N)" and a chevron. It has the columns
/// and the type of the rows over it (item 4166): the glyph where their faces stand, the words where their names begin.
struct HiddenRowLabel: View {
    let count: Int
    /// The width of the rows' faces, and what stands between a face and a name.
    let face: CGFloat
    let spacing: CGFloat

    var body: some View {
        HStack(spacing: spacing) {
            Symbol(name: "eye.slash", context: .row).foregroundStyle(Tone.secondary).frame(width: face).accessibilityHidden(true)
            Text(String(localized: "Hidden (\(count))", comment: "The row at the end of a list that opens the hidden chats or bots; the argument is how many"))
                .textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text)
                .frame(maxWidth: .infinity, alignment: .leading)
            Image(pen: "chevron.right").font(.system(.footnote, weight: .semibold)).foregroundStyle(Tone.tertiary).accessibilityHidden(true)
        }
        .frame(minHeight: Metric.hit)
        .contentShape(Rectangle())
    }
}

/// Unhide beside a hidden row (item 3854): a quiet glyph, so the row keeps the list's own words and measure.
struct UnhideButton: View {
    /// Whose row it stands in, which VoiceOver says after Unhide.
    let name: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Symbol(name: "eye", context: .row).foregroundStyle(Tone.secondary)
                .frame(width: Metric.hit, height: Metric.hit, alignment: .trailing)
                .contentShape(Rectangle())
        }
        // A style of its own: a row's only plain or default button takes a tap anywhere on the row.
        .buttonStyle(.borderless)
        .accessibilityLabel(String(localized: "Unhide", comment: "Swipe, menu and button: brings a hidden chat or bot back into the list"))
        .accessibilityValue(name)
    }
}

/// A chats list's last row (item 3583): Show more chats while the Mac may hold older ones (item 2983), else, at the
/// most it answers, a quiet note that only the latest stand here. Home, Chats and Hidden share it. The prefix
/// identifies the list for the button and the cap note.
struct ChatListEnd: View {
    let footer: ChatListFooter
    let prefix: String
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        if footer.showsMoreChats {
            Button { model.showMoreChats() } label: {
                Text(String(localized: "Show more chats", comment: "Chats list: reads the next older chats from the Mac"))
                    .textRole(.body).foregroundStyle(Tone.text)
                    .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .center)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .listRowBackground(Tone.ground)
            .listRowSeparator(.hidden)
            .listRowInsets(EdgeInsets(top: Space.s, leading: Space.gutter, bottom: Space.s, trailing: Space.gutter))
            .accessibilityIdentifier(prefix + ".showMore")
        } else if footer.showsCapNote {
            Text(String(localized: "Showing your latest \(ChatListWindow.most) chats.", comment: "Chats list end: the Mac answers no more chats than the argument, so only the latest stand here"))
                .textRole(.footnote).foregroundStyle(Tone.secondary)
                .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .center)
                .listRowBackground(Tone.ground)
                .listRowSeparator(.hidden)
                .listRowInsets(EdgeInsets(top: Space.s, leading: Space.gutter, bottom: Space.s, trailing: Space.gutter))
                .accessibilityIdentifier(prefix + ".latestCap")
        }
    }
}

/// The chats the owner hid (item 2465), each with Unhide (a swipe, its menu, or its button). Nothing of them went: their
/// asks and notifications still come, and a chat that waits on the owner stands back in the list until answered. Opened
/// under a search, it holds that search's matches alone (item 3583); its rows fold to three like a section's, and its
/// end reads older chats as the chats list's does.
struct HiddenChatsList: View {
    let scope: ChatListScope
    var query: String = ""
    @Environment(AppModel.self) private var model: AppModel

    private var rows: [ThreadRow] {
        let bots: [Bot] = model.bots
        let groups: [GroupChat] = model.groups
        let pending: [String: Bool] = model.hidesOnTheirWay
        let hidden: [ThreadRow] = model.list.ordered.filter { scope.holds($0, bots: bots, groups: groups) && standsHidden($0, pending: pending) }
        let words: String = query.trimmingCharacters(in: .whitespaces)
        return words.isEmpty ? hidden : hidden.filter { chatMatches($0, words) }
    }

    var body: some View {
        List {
            Text(String(localized: "Hidden chats stay on your Mac. Their questions and notifications still reach you.", comment: "Hidden chats list: what hiding does"))
                .textRole(.footnote).foregroundStyle(Tone.secondary)
                .listRowBackground(Tone.ground).listRowSeparator(.hidden)
            FoldedRows(
                section: "chats.hidden", items: rows, id: \.summary.id,
                kept: { row in rowState(row) != .rest || row.summary.hasUnread || row.asks > 0 },
                current: { _ in false },
                showsAll: !query.trimmingCharacters(in: .whitespaces).isEmpty
            ) { row in
                HStack(spacing: Space.s) {
                    ChatRow(chat: rowModel(row))
                    UnhideButton(name: row.summary.title) { unhide(row) }
                        .accessibilityIdentifier("hidden.unhide." + row.summary.id)
                }
                .listRowBackground(Tone.ground)
                .listRowSeparator(.hidden)
                .listRowInsets(EdgeInsets(top: Space.xxs, leading: Space.gutter, bottom: Space.xxs, trailing: Space.gutter))
                .swipeActions(edge: .trailing) {
                    Button { unhide(row) } label: { AppMenuLabel(String(localized: "Unhide", comment: "Swipe, menu and button: brings a hidden chat or bot back into the list"), systemImage: "eye") }
                        .tint(Tone.glyph)
                }
                .contextMenu {
                    Button { unhide(row) } label: { AppMenuLabel(String(localized: "Unhide", comment: "Swipe, menu and button: brings a hidden chat or bot back into the list"), systemImage: "eye") }
                }
                // A container of its own, or the row's name would take the place of the button's.
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("hidden.row." + row.summary.id)
            }
            let end: ChatListFooter = chatListFooter(
                query: query, hidden: rows.count, hiddenMatches: rows.count,
                shown: model.list.rows.count, limit: model.chatLimit, selecting: false)
            if end.showsMoreChats || end.showsCapNote { ChatListEnd(footer: end, prefix: "hidden") }
        }
        .listStyle(.plain)
        .pageGround()
        .overlay {
            if rows.isEmpty, query.trimmingCharacters(in: .whitespaces).isEmpty {
                EmptyState(
                    title: String(localized: "Nothing hidden", comment: "Hidden chats list: empty state title"), systemImage: "eye",
                    detail: String(localized: "Swipe a chat to the left to hide it from the list.", comment: "Hidden chats list: empty state detail"),
                    actionTitle: nil, action: {})
            }
        }
        .navigationTitle(String(localized: "Hidden", comment: "Title of the list of hidden chats or bots"))
        .navigationBarTitleDisplayMode(.inline)
    }

    private func rowModel(_ row: ThreadRow) -> ChatRowModel { listRowModel(row, scope: scope, model: model) }

    private func unhide(_ row: ThreadRow) {
        model.perform(.hide(thread: row.summary.id, hidden: false))
    }
}

/// Whether a chat holds work the daemon will not delete under (`WORKING_STATUSES`: queued, running, blocked, ending), as
/// `delete_threads` refuses it (pure). An ask a run left for the owner (item 2223) holds none: the chat goes with it.
func chatHoldsWork(_ row: ThreadRow) -> Bool {
    ["queued", "running", "blocked", "ending"].contains(row.summary.latestStatus)
}

extension AppModel {
    /// The list told the owner of the refused deletes.
    func forgetRefusedDeletes() {
        guard let engine else { return }
        Task { await engine.store.forgetRefusedDeletes() }
    }

    /// What the owner did in the chat and the Mac did not take, not said yet (item 3639).
    func refusedDoings(in thread: String) -> [RefusedDoing] {
        let told: Set<String> = toldOf(thread, chat(thread)?.view)
        return refusedDoings.filter { told.contains($0.thread) }
    }

    /// The toast that says the newest of `refused`, which are told with it; `nil` when there is none.
    func tellRefused(_ refused: [RefusedDoing]) -> ToastMessage? {
        guard let newest: RefusedDoing = refused.last, let engine else { return nil }
        Task { await engine.store.forgetRefusedDoings(Set(refused.map(\.id))) }
        return ToastMessage(id: UUID(), text: refusedDoingWords(newest), systemImage: "exclamationmark.triangle", actionTitle: nil)
    }
}

/// The chat list's sections (PLAN §23): the pinned chats on top whatever their state, then the chats that wait for
/// the owner, those at work, and the rest newest first.
struct ChatListSections: Equatable {
    let pinned: [ThreadRow]
    let needsYou: [ThreadRow]
    let working: [ThreadRow]
    let recent: [ThreadRow]
    /// The chats of Dot's own work (its schedules', its initiative's, what it sends the agents, the code reviews), last
    /// and apart from the owner's conversations, as the web folds them (item 1923); one that waits on the owner stands
    /// under Needs you.
    let dotsWork: [ThreadRow]
}

/// The rows of a chats list by section (pure). Among the chats at rest those with something unread stand first (item
/// 4323), each part by its last move, as the chats sheet's own rows do (`botChatRows`): what the mark on the way here
/// counted is met first, not under a screen of read chats. `groups` are the ids of the owner's group chats, whose chats
/// are all their conversations, a schedule's among them (`ordinaryUnread`).
func chatListSections(_ rows: [ThreadRow], groups: Set<String>) -> ChatListSections {
    func isTalk(_ row: ThreadRow) -> Bool { isConversation(row.summary) || row.summary.actorId.map(groups.contains) == true }
    let pinned: [ThreadRow] = rows.filter { $0.summary.pinnedAt != nil }
    let rest: [ThreadRow] = rows.filter { $0.summary.pinnedAt == nil }
    let needsYou: [ThreadRow] = rest.filter { chatStatus(of: $0) == .waitingOnYou }
    let talk: [ThreadRow] = rest.filter { isTalk($0) && chatStatus(of: $0) != .waitingOnYou }
    let atRest: [ThreadRow] = talk.filter { ![.working, .starting].contains(chatStatus(of: $0)) }
    return ChatListSections(
        pinned: pinned, needsYou: needsYou,
        working: talk.filter { [.working, .starting].contains(chatStatus(of: $0)) },
        recent: atRest.filter { $0.summary.hasUnread } + atRest.filter { !$0.summary.hasUnread },
        dotsWork: rest.filter { !isTalk($0) && chatStatus(of: $0) != .waitingOnYou })
}

/// What a chat row shows.
struct ChatRowModel: Equatable {
    let id: String
    let title: String
    let preview: String
    let time: String
    let status: ChatStatus?
    /// Whose face the row wears (item 2129).
    let face: RowFace
    /// Where it stands (item 1920).
    let state: RowState
    /// The chat's unsent draft words, marked on its row (item 3578); empty when it holds none.
    let draftWords: String
    /// It holds something the owner has not read, a task's among it, as the marks on the way to it count
    /// (`ordinaryUnread`, item 4323): Dot's own work is none of it, a group's is.
    let unread: Bool

    /// `owner` is whose chat it is on the home (a bot's or a group chat's id, item 3272): the row then wears that
    /// owner's face, as the home's own rows do. Without it the face is the chat's actor's, as a chat list reads it.
    init(row: ThreadRow, now: Date, bots: [Bot], owner: String? = nil, groups: [GroupChat] = [], draft: String = "") {
        id = row.summary.id
        title = row.summary.title
        preview = row.summary.lastMessage
        time = rowTime(row.summary.latestCreatedAt, now: now)
        status = chatStatus(of: row)
        face = owner.map { ownerFace(owner: $0, bots: bots, groups: groups) } ?? rowFace(actor: row.summary.actorId, bots: bots)
        state = rowState(row)
        draftWords = draft
        unread = ordinaryUnread(row, group: groups.contains { $0.id == (owner ?? row.summary.actorId) })
    }

    /// The outcome word of a chat at rest whose run ended unseen ("Done", "Failed", "Partly done", "Not verified"); the
    /// states say the rest.
    var outcome: ChatStatus? {
        state == .rest && (status == .done || status == .failed || status == .partlyDone || status == .notVerified) ? status : nil
    }

}

/// What a row of a chats list, or of its Hidden list, shows.
@MainActor func listRowModel(_ row: ThreadRow, scope: ChatListScope, model: AppModel) -> ChatRowModel {
    ChatRowModel(
        row: row, now: .now, bots: model.bots, owner: scope.owner(of: row, groups: model.groups), groups: model.groups,
        draft: model.draftMark(of: row.summary.id))
}

/// Whose face a chat row wears: Dot's, a bot's in its look, a team's bots, or the neutral avatar (item 2129).
enum RowFace: Equatable {
    case dot
    case bot(id: String, look: AgentLook?)
    case team(members: [TeamMember])
    case other
}

/// The face of a chat whose actor is `actor` (its `actor_id`: an agent or a team; `nil` for Dot), among the
/// owner's `bots`. Pure.
func rowFace(actor: String?, bots: [Bot]) -> RowFace {
    guard let actor, actor != dotAgentId else { return .dot }
    guard let bot = bots.first(where: { $0.id == actor }) else { return .other }
    return .bot(id: bot.id, look: bot.record.look)
}

/// The face of a chat the home lists under `owner` (item 3272): the owner's own, as its row in the whole list
/// wears it — Dot's, the bot's in its look, or the group chat's bots. The chat's actor is not asked: a group
/// chat's actor is its team's id, which no bot wears, and a bot's chat may last have run under another agent, so
/// reading the actor left filtered rows with the neutral person glyph. Pure.
func ownerFace(owner: String, bots: [Bot], groups: [GroupChat]) -> RowFace {
    if let group = groups.first(where: { $0.id == owner }) { return .team(members: group.team.members ?? []) }
    if owner == dotAgentId { return .dot }
    guard let bot = bots.first(where: { $0.id == owner }) else { return .other }
    return .bot(id: bot.id, look: bot.record.look)
}

/// The chat list's own title, where the page or sheet around it does not already say "Chats" (item 3519).
private struct ChatListTitle: ViewModifier {
    let shows: Bool

    func body(content: Content) -> some View {
        if shows {
            content.navigationTitle(String(localized: "Chats", comment: "Title of the chat list")).navigationBarTitleDisplayMode(.inline)
        } else {
            content
        }
    }
}

/// A chat in the list (item 3519): two plain lines — the title, and under it where the chat stands or its last line,
/// with an unseen outcome folded into that line ("Done · …") — and its tabular time, always shown. Every row wears the
/// face of its bot, Dot or group, and one with something unread a heavier title and an accent dot under its time, as the
/// home's rows do (item 4323: in a bot's own list neither stood, and an unread chat looked like any other). VoiceOver
/// reads one label. Every face lives while its chat works (item 2129), on the faces' one clock. At accessibility sizes
/// the lines may wrap and the face goes.
struct ChatRow: View {
    let chat: ChatRowModel
    /// On the home's filtered lists (Unread, Needs you, Working) the row is the home's own row (item 3272): the
    /// 44 pt face, `Space.m` to the words, one line each and the 72 pt pitch of a bot's or group chat's row, the
    /// page gutter inside it. In a chat list it keeps that list's smaller pitch.
    var onHome: Bool = false
    /// What a chat waiting on the owner wants (item 3624), from `waitingWords`: the second line then says it in
    /// `Tone.warn`, an accent dot stands under the time, and VoiceOver reads the title and what it wants.
    var waitingWords: String? = nil
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.listDensity) private var density: ListDensity

    private var faceSize: CGFloat { onHome ? 44 : 32 }

    /// The dot of a chat that waits on the owner or holds something unread, under its time as a bot's row has it (items
    /// 3624, 3967 and 4323).
    private var dot: some View { UnreadMark(ended: false) }

    /// At the accessibility sizes a row of Home shows its words whole (item 4268), one of a list two lines of them.
    private var growsWhole: Bool { onHome && dynamicTypeSize.isAccessibilitySize }
    private var rowLineLimit: Int? { growsWhole ? nil : dynamicTypeSize.isAccessibilitySize ? 2 : 1 }

    var body: some View {
        let row: ListRowMetrics = density.metrics
        // The one quiet sign of words waiting in the chat (item 3578), recovered ones among them.
        let draftLine: String? = chat.draftWords.isEmpty ? nil
            : String(localized: "Draft · \(chat.draftWords)", comment: "Chat row: the chat holds an unsent draft; the argument is its words")
        HStack(alignment: onHome ? .center : .top, spacing: onHome ? Space.m : Space.s) {
            if onHome || !dynamicTypeSize.isAccessibilitySize {
                switch chat.face {
                case .dot:
                    DotFace(size: faceSize)
                case .bot(let id, let look):
                    LivingFace(alive: chat.state.isLive, seed: hueHash(id), size: faceSize) { BotFaceDrawing(id: id, look: look, size: faceSize, pose: $0) }
                case .team(let members):
                    TeamFaces(members: members, size: onHome ? 27 : 20, most: 2)
                        .frame(width: faceSize, height: faceSize)
                case .other:
                    LivingFace(alive: chat.state.isLive, seed: hueHash(chat.id), size: faceSize) { _ in AgentAvatar(size: faceSize) }
                }
            }
            VStack(alignment: .leading, spacing: onHome ? 2 : Space.xxs) {
                HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                    Text(chat.title).textRole(.body).fontWeight(chat.unread ? .semibold : .medium).foregroundStyle(Tone.text)
                        .lineLimit(rowLineLimit).fixedSize(horizontal: false, vertical: growsWhole)
                        .accessibilityIdentifier(dynamicTypeSize.isAccessibilitySize ? "chats.wrappedTitle" : "chats.oneLineTitle")
                    Spacer(minLength: Space.xs)
                    if !dynamicTypeSize.isAccessibilitySize { RowTrailing(time: chat.time) }
                }
                if let waitingWords {
                    HStack(spacing: Space.xs) {
                        Text(waitingWords).textRole(.footnote).foregroundStyle(Tone.warn)
                            .lineLimit(rowLineLimit).fixedSize(horizontal: false, vertical: growsWhole)
                        Spacer(minLength: Space.xs)
                        dot
                    }
                } else if chat.unread {
                    HStack(spacing: Space.xs) {
                        secondLine(draftLine)
                        Spacer(minLength: Space.xs)
                        dot
                    }
                } else {
                    secondLine(draftLine)
                }
                if dynamicTypeSize.isAccessibilitySize { RowTrailing(time: chat.time) }
            }
        }
        .padding(.horizontal, onHome ? Space.gutter : 0)
        .frame(minHeight: onHome ? row.homeHeight : row.describedHeight)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(
            waitingWords.map { [chat.title, $0].joined(separator: ", ") }
                ?? [
                    chat.title, chat.unread ? String(localized: "Unread", comment: "Chat list filter: chats with something unread") : nil,
                    rowStateWords(chat.state) ?? chat.outcome?.word, draftLine, chat.preview, chat.time,
                ]
                    .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", "))
    }

    /// The line under the title: unsent words, how its run ended unseen, else where it stands or what was said last.
    @ViewBuilder private func secondLine(_ draftLine: String?) -> some View {
        if let draftLine {
            // The owner's own unsent words, which may be pages: the row shows how they begin.
            Text(draftLine).textRole(.footnote).foregroundStyle(Tone.secondary)
                .lineLimit(dynamicTypeSize.isAccessibilitySize ? 2 : 1)
        } else if let outcome = chat.outcome {
            (Text(outcome.word).fontWeight(.semibold).foregroundStyle(outcome.tone.color)
                + Text(chat.preview.isEmpty ? "" : " · " + chat.preview).foregroundStyle(Tone.secondary))
                .textRole(.footnote).lineLimit(rowLineLimit).fixedSize(horizontal: false, vertical: growsWhole)
        } else if chat.state != .rest || !chat.preview.isEmpty {
            RowStateLine(state: chat.state, preview: chat.preview, lineLimit: rowLineLimit)
                .textRole(.footnote)
                .fixedSize(horizontal: false, vertical: growsWhole)
        }
    }
}

/// A new chat (PLAN §24) on the chat screen's own ground: the bot's face and name (its role, or for Dot a line of what to
/// ask) centred above the composer, which carries the model chip. The chat's settings are chosen before the first message
/// (model, level, fast mode, approvals, plan first) and go with it (`POST /runs`); once sent, the chat opens at once under
/// the outbox's key (item 1849). The one view of a bot's empty chat: a bot with no chat yet shows it in place, and every
/// New chat (the bot's ⋯ menu, its profile, its chat list) pushes it as a chat (`PushedNewChat`, item 1916).
struct BotNewChat: View {
    /// The bot the chat is with (`dotAgentId` for Dot).
    let botId: String
    /// The owner's team the chat is with (item 2225), Dot leading its bots; `nil` for a chat with the bot alone. A team's
    /// first message is written on this same screen, with photos, files and the chat's settings like any chat.
    let team: TeamDetail?
    /// The chat was kept in the outbox under this key.
    let opened: (String) -> Void
    var focusesComposer: Bool = false  // ⇧⌘O opened it (item 3556): the composer takes the focus as it appears.
    #if DEBUG
        /// The day's sample activity and away card, handed in by the fixture scene alone (item 3553): never in a
        /// release build, where the day reads the Mac or, with its switch off, nothing.
        var homeDaySample: ActivityView? = nil
        var homeDayAwaySample: AwayView? = nil
        /// The choices a new chat opens with, handed in by the fixture scene alone (item 3582): a fixture keeps no
        /// draft and no standing choices, so the scene names what was kept.
        var keptChoicesSample: ChatSettingsDraft? = nil
    #endif
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.botChat) private var botChat: BotChat?
    @Environment(\.locale) private var locale: Locale
    @State private var text: String = ""
    /// The composer's dictation: held here so that its notice stands over the box (item 3809).
    @State private var voice: VoiceInput = VoiceInput()
    @State private var attachments: [ComposerAttachment] = []
    @State private var loadedDraft: String?
    @State private var keepingMessage: Bool = false
    @State private var settings: ChatSettingsDraft = ChatSettingsDraft(choices: .daemons, planFirst: false, once: nil)
    /// The owner confirmed the settings sheet here: the models landing after that must not open the chat again over
    /// the pick.
    @State private var pickedSettings: Bool = false
    @State private var choosing: Bool = false
    /// The words could not be kept in the outbox (the disk): said above the composer, the words stay.
    @State private var notKept: Bool = false
    private var bot: Bot? { model.bots.first { $0.id == botId } }
    /// Settings › Chat › Show Dot in chats (item 3009): Dot in the header of a new chat with Dot as in the chat it starts.
    @AppStorage(PrefKey.showMascot) private var showsMascot: Bool = true
    /// Settings › Chat › Size (item 4064): the greeting's mascot, as in the empty chat it becomes.
    @AppStorage(PrefKey.mascotSize) private var mascotSize: MascotSize = .medium
    /// Settings › Chat › Messages › Show the day in a new chat (item 3553): off until turned on, kept on this phone.
    @AppStorage(PrefKey.showHomeDay) private var showHomeDay: Bool = false
    /// The day's activity and away card, read only while the day shows; `nil` before they land and whenever it
    /// does not show.
    @State private var dayActivity: ActivityView?
    @State private var dayAway: AwayView?
    @State private var showsAllAway: Bool = false
    /// The moment Mark as read last moved to here, so a read already on its way cannot bring the card back.
    @State private var awayMarkedUntil: Double?
    /// A Today strip row's chat, opened over the new chat.
    @State private var openedDayChat: BotRoute?
    /// Dot's mascot session for the empty chat (item 3067): the greeting's large mascot is the one player, so the
    /// header keeps Dot's name alone. At rest while the owner writes: typing is no signal.
    @State private var mascot: MascotSession = MascotSession()

    private var mascotFeed: MascotFeed { MascotFeed(connected: model.transport == .up) }

    /// Whether the greeting shows the large mascot: a new chat with Dot alone, the mascot on (item 3067).
    private var mascotGreeting: Bool { showsMascot && team == nil && botId == dotAgentId }

    /// Whether the day stands in this new chat (item 3553): its switch on, under the mascot greeting's own gate.
    private var showsDay: Bool { homeDayShown(switchOn: showHomeDay, mascotGreeting: mascotGreeting) }

    /// The away card as it stands: nothing while nothing happened (or it was marked read), as in Activity.
    private var dayAwayCard: AwayView? { dayAway.flatMap { awayLine($0).isEmpty ? nil : $0 } }

    /// Dot in the middle of the header of a new chat with Dot (item 3009), its name alone while the greeting's
    /// mascot shows (item 3067).
    private var mascotHead: MascotHead? {
        guard showsMascot, team == nil, botId == dotAgentId, let botChat else { return nil }
        return MascotHead(
            name: botChat.record.name, atWork: nil, session: mascot, feed: mascotFeed, size: mascotSize, showsPlayer: false,
            offersChats: botChat.offersSwitch(botChat.switchRows(in: model)), wordsSized: { _ in })
    }

    /// Dot's welcome stands while Dot has no chat at all (item 2185): the list is read and empty.
    private var welcomes: Bool {
        team == nil && botId == dotAgentId && model.list.freshness == .live && model.list.ordered.isEmpty && model.pendingChats.isEmpty
    }

    /// The agent the chat is with (`nil`: Dot, who also leads a team).
    private var agent: String? { botId == dotAgentId ? nil : botId }

    /// The draft of this new chat: each bot's own, and each team's.
    private var draftKey: String { team.map { "\(AppModel.newChatDraft).team.\($0.record.id)" } ?? AppModel.newChatDraft(agent: agent) }

    /// The opening choices settled again over the models and defaults as they now stand, until the owner picks.
    private func settleOpening() {
        guard !pickedSettings, keptChoices == nil, loadedDraft == draftKey else { return }
        let draft: PhoneDraft = model.draftShelf?.read(draftKey) ?? PhoneDraft()
        settings = model.standingChoices.opening(with: draft, providers: model.models, defaultModel: model.chatDefaults?.model)
    }

    /// The fixture scene's kept choices, where there are any; `nil` in a release build.
    private var keptChoices: ChatSettingsDraft? {
        #if DEBUG
            keptChoicesSample
        #else
            nil
        #endif
    }

    /// What a new chat's pickers offer (item 2431): the daemon's skills, each plugin's among them, its MCP starters and
    /// the bots, groups and accounts, as in an existing chat. The new chat has no changed files yet.
    private var starterCatalog: ComposerCatalog {
        ComposerCatalog(
            skills: skillItems(model.palette?.skills ?? []), prompts: mcpStarterItems(model.palette?.prompts ?? []),
            agents: botPickerItems(model.agents), teams: groupPickerItems(model.teams), chats: [],
            accounts: accountItems(model.palette?.accounts ?? []), files: [])
    }

    private var starterSuggestions: ComposerSuggestions {
        let catalog: ComposerCatalog = starterCatalog
        return ComposerSuggestions(sections: { trigger in
            pickerSections(trigger, commands: composerCommands([.plan]), catalog: catalog, limit: 8)
        })
    }

    private var chip: ModelChoice? {
        guard let ref = effectiveModel(settings.choices, defaultRef: model.chatDefaults?.model) else { return nil }
        return ModelChoice(
            ref: ref, label: model.modelLabel(ref), mode: ChatModeChoice.of(settings.choices), effort: settings.choices.effort, once: settings.once,
            fast: settings.choices.speed == "fast")
    }

    /// The page itself; `body` adds the draft and the choices it opens on, split so the compiler checks each half.
    private var page: some View {
        VStack(spacing: 0) {
            // The bot was made, but its first meeting did not start: why, so that a first message is the owner's informed next step.
            if let problem = model.welcomeProblems[botId] {
                FailureBanner(failure: problem, retry: nil)
                    .padding(.horizontal, Space.gutter)
            }
            Spacer(minLength: 0)
            if let team { teamGreeting(team) } else if let bot { greeting(bot) }
            Spacer(minLength: 0)
            if notKept {
                Notice(
                    tone: .failure, message: messageStorageFailure(),
                    dismiss: { notKept = false }
                )
                .padding(.horizontal, Space.s)
            }
            if showsDay {
                // The now line over the composer (item 3553); the strip under it, below.
                Text(dayActivity.map(homeDayNowLine) ?? String(localized: "Reading your Mac…", comment: "Settings: a page waits for its first read"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity).padding(.horizontal, Space.gutter).padding(.bottom, Space.xs)
                    .accessibilityIdentifier("homeDay.now")
            }
            ComposerNotices(voice: voice, talk: nil)
                .padding(.horizontal, Space.s)
                .padding(.bottom, Space.xs)
            ComposerView(
                // A dictation that ends as the page goes hands its words after the page, which keeps the draft, is gone.
                text: Binding(get: { text }, set: { words in
                    text = words
                    if voice.phase.isActive, loadedDraft == draftKey { model.keep(draft: words, of: draftKey) }
                }), attachments: $attachments, quote: .constant(nil),
                placeholder: team != nil ? String(localized: "Message the team", comment: "Group chat: the placeholder of the new chat's box") : bot.map { messagePlaceholder($0.record.name, locale: locale) }
                    ?? String(localized: "Message Dot", comment: "Placeholder of the composer"),
                buttons: composerButtons(
                    hasContent: !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !attachments.isEmpty, runActive: false, editing: false),
                perform: { _ in send() }, model: chip, openSettings: { choosing = true }, suggestions: starterSuggestions,
                focusesOnAppear: focusesComposer, voice: voice)
            .disabled(keepingMessage)
            .padding(.horizontal, Space.s)
            .padding(.bottom, Space.xs)
            if showsDay, dayAwayCard != nil || !(dayActivity.map(homeDaySections) ?? []).isEmpty {
                // While you were away over the Today strip under the composer (item 3553, the web's order), in
                // their own scroll so the composer stays put.
                ScrollView {
                    VStack(alignment: .leading, spacing: Space.groupedGutter) {
                        if let dayAwayCard {
                            AwayCard(view: dayAwayCard, showsAll: $showsAllAway, open: openDayRun) { await markDayAwayRead(dayAwayCard) }
                                .accessibilityElement(children: .contain)
                                .accessibilityIdentifier("homeDay.away")
                        }
                        if let dayActivity, !homeDaySections(dayActivity).isEmpty {
                            HomeDayStrip(activity: dayActivity, open: openDayRow)
                        }
                    }
                    .padding(.horizontal, Space.gutter)
                }
                // No scroll-edge band over the new chat either (item 3605): the day strip scrolls under a
                // header with no background of its own, as in Dot's chat.
                .scrollEdgeEffectHidden(true, for: .top)
                .frame(maxHeight: 280)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .navigationDestination(item: $openedDayChat) { route in PushedBotChat(route: route) { openedDayChat = nil } }
        // A container: its own name for the tests, and the composer's and the greeting's kept (an identifier on a plain
        // stack is handed down to every element in it, so the composer's field read as "botNewChat").
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("botNewChat")
        .background(Tone.ground)
        .navigationTitle(team?.record.name ?? (botChat == nil ? bot?.record.name ?? "" : ""))
        .navigationBarTitleDisplayMode(.inline)
        .modifier(EmptyBotHeader(chat: botChat, mascot: mascotHead))
        .toolbarBackground(.hidden, for: .navigationBar)
        .task { await model.loadModels() }
        .task { await model.loadPalette() }
        // The day reads the activity and the away card when it shows, again as the list's stream tells a run moved
        // and when the link is up again (item 3553); off, `loadHomeDay` reads nothing and marks nothing.
        .task(id: "\(showsDay)-\(model.heard)-\(model.transport == .up)") {
            let day = await loadHomeDay(shown: showsDay) {
                async let activity = readDay()
                async let away = readAwayDay()
                return await (activity, away)
            }
            guard !Task.isCancelled else { return }
            dayActivity = day?.0
            // A failed away read keeps the card that stands, as on the web; a read one replaces it, unless it was
            // asked from before Mark as read moved the moment on (its `since` then predates the mark).
            if case .loaded(let away)? = day?.1 {
                dayAway = away.flatMap { card in awayMarkedUntil.map { card.since >= $0 ? card : nil } ?? card }
            } else if day == nil {
                dayAway = nil
            }
        }
    }

    var body: some View {
        page
        // The new chat keeps its half-written words like a chat does (and holds those a reset left unsent).
        .onChange(of: draftKey, initial: true) { _, key in
            let (draft, files) = model.draftShelf?.recover(key) ?? (PhoneDraft(), [])
            loadedDraft = key
            text = draft.words
            attachments = files
            // The choices last kept open the new chat, as on the web (item 3582): its draft's own over the standing.
            pickedSettings = false
            settings = keptChoices ?? model.standingChoices.opening(with: draft, providers: model.models, defaultModel: model.chatDefaults?.model)
        }
        // The models and the Mac's defaults land after the draft, in either order: until the owner picks, what they
        // rule out (a level or a choice for one message the model lacks, fast mode without it) is left out of the
        // opening choices, and the level kept for the daemon's model is applied once it is named.
        .onChange(of: model.models) { _, _ in settleOpening() }
        .onChange(of: model.chatDefaults) { _, _ in settleOpening() }
        .onChange(of: text) { _, words in if loadedDraft == draftKey { model.keep(draft: words, of: draftKey) } }
        .onChange(of: attachments) { _, files in
            if loadedDraft == draftKey, !model.keepExtras(quote: nil, files: files, of: draftKey) { notKept = true }
        }
        .sheet(isPresented: $choosing) {
            ChatSettingsSheet(
                initial: settings, providers: model.models, defaults: model.chatDefaults, standing: model.standingChoices,
                problem: model.modelsProblem,
                retry: { Task { await model.loadModels() } },
                confirm: { picked in
                    settings = picked
                    pickedSettings = true
                    model.keepNewChatChoices(picked, of: draftKey)
                    choosing = false
                }, cancel: { choosing = false })
                .task { await model.refreshModels() }
        }
    }

    /// The bot's face and name, with its role under them, centred; Dot's empty chat shows the large mascot instead
    /// of the face (item 3067), the header's small one standing down.
    private func greeting(_ bot: Bot) -> some View {
        VStack(spacing: Space.s) {
            if mascotGreeting {
                DotMascot(session: mascot, feed: mascotFeed, size: mascotSize.hero)
            } else {
                BotFace(id: bot.id, look: bot.record.look, size: 72)
            }
            Text(bot.record.name).dotRole(.profileName).foregroundStyle(Tone.text).multilineTextAlignment(.center)
            if !bot.record.role.isEmpty {
                Text(shownRole(bot.record)).textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.center)
            } else if bot.isDot && welcomes {
                WelcomeMessage(text: welcomeWords(name: bot.record.name))
            } else if bot.isDot {
                Text(String(localized: "Ask Dot for anything: a task, a lesson, an errand on the Mac.", comment: "Dot's empty chat (and the component gallery): what to ask Dot"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.center)
            }
        }
        .padding(.horizontal, Space.gutter)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("newChat.greeting")
    }

    /// The team's bots' faces side by side, its name and what it is for, centred: Dot hands each bot its part.
    private func teamGreeting(_ team: TeamDetail) -> some View {
        VStack(spacing: Space.s) {
            HStack(spacing: -Space.s) {
                ForEach(team.members.prefix(5)) { member in BotFace(id: member.id, look: member.look, size: 48) }
            }
            Text(team.record.name).dotRole(.profileName).foregroundStyle(Tone.text).multilineTextAlignment(.center)
            Text(team.record.purpose.isEmpty
                 ? String(localized: "Dot leads the team: it hands each bot its part and puts their answers together.", comment: "Group chat: how a team's chat works")
                 : team.record.purpose)
                .textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.center)
        }
        .padding(.horizontal, Space.gutter)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("newChat.greeting")
    }

    /// The activity the day draws: the fixture scene's sample in a debug build, else the Mac's own read.
    private func readDay() async -> ActivityView? {
        #if DEBUG
            if let homeDaySample { return homeDaySample }
        #endif
        return await model.read { api throws(DaemonRequestError) in try await api.activity() }.value
    }

    /// The away card the day draws: the fixture scene's sample in a debug build, else Activity's whole-card read
    /// (the first visit from any device marks the moment and shows nothing, as on the web).
    private func readAwayDay() async -> Loadable<AwayView?> {
        #if DEBUG
            if let homeDayAwaySample { return .loaded(homeDayAwaySample) }
        #endif
        return await model.awayCard()
    }

    /// A Today strip row opens its run's chat, as Activity's rows do (item 3553).
    private func openDayRow(_ row: ActivityRow) {
        guard let run = runOpened(by: row) else { return }
        openDayRun(run, rootThread: row.rootThreadId)
    }

    /// An away card row opens its run's chat, as Activity's card does (item 3553).
    private func openDayRun(_ run: String) { openDayRun(run, rootThread: nil) }

    private func openDayRun(_ run: String, rootThread: String?) {
        Task {
            if case .success(let target) = await model.resolveRun(run, rootThread: rootThread) {
                openedDayChat = model.route(to: target)
            }
        }
    }

    /// Mark as read moves the away moment on for every device, as in Activity; the fixture scene's sample is
    /// cleared where it stands and never sent to the Mac. A failed write leaves the card, as a failed read does.
    private func markDayAwayRead(_ away: AwayView) async {
        #if DEBUG
            if homeDayAwaySample != nil {
                awayMarkedUntil = away.until
                dayAway = nil
                showsAllAway = false
                return
            }
        #endif
        if case .success = await model.write({ api throws(DaemonRequestError) in try await api.markAwayRead(until: away.until) }) {
            awayMarkedUntil = away.until
            dayAway = nil
            showsAllAway = false
        }
    }

    private func send() {
        let typed: String = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let files: [OutgoingAttachment] = attachments.compactMap(\.outgoing)
        guard !keepingMessage, files.count == attachments.count, !typed.isEmpty || !files.isEmpty else { return }
        // A `/skill` or `@account` of the catalog becomes a pick of the first message, as in an existing chat (item 2431);
        // a message that is only picks keeps its words, so that the run has a goal.
        let (picked, typedPicks): (String, MessagePicks) = messagePicks(typed, catalog: starterCatalog)
        let said: String = picked.isEmpty ? typed : picked
        let words: String = said.isEmpty ? attachmentMessage() : said
        let ref: String? = effectiveModel(settings.choices, defaultRef: model.chatDefaults?.model)
        let efforts: [String] = model.models.flatMap(\.models).first { $0.ref == ref }?.efforts ?? []
        let planFirst: Bool = settings.choices.mode != "chat" && (settings.planFirst || typedPicks.planFirst)
        let once: String? = messageOnce(armed: settings.once, typed: words, efforts: efforts)
        // A chat sends no goal mode, though the kept one stands in the choices for another mode (item 3582).
        let choices: ChatChoices = settings.choices.mode == "chat" ? settings.choices.with(goalMode: nil) : settings.choices
        let start: ChatStart = (team.map { ChatStart(team: $0.record.id, choices: choices, planFirst: planFirst, once: once) }
            ?? ChatStart(choices: choices, planFirst: planFirst, once: once)).with(picks: typedPicks)
        let sentWords = text
        let sentFiles = attachments
        keepingMessage = true
        Task {
            defer { keepingMessage = false }
            if let key = await model.startChat(words, files: files, start: start, agent: agent) {
                model.keepSentFiles(key, sentFiles)
                notKept = false
                model.sentDraft(sentWords, quote: nil, files: sentFiles, in: draftKey)
                // A choice for one message and plan first were that message's: gone once it is sent (item 3582).
                settings.once = nil
                settings.planFirst = false
                opened(key)
            } else {
                notKept = true
            }
        }
    }
}

/// A new chat with a bot, pushed like any chat (item 1916): the empty chat until the first message, then, in the same
/// screen, the chat that message starts (the starting chat, then the chat once the daemon names it). Back goes to where
/// the owner came from.
struct PushedNewChat: View {
    let botId: String
    /// The bot's header of the chat it is pushed from (a destination does not inherit it).
    let header: BotChat?
    var focusesComposer: Bool = false  // ⇧⌘O pushed it (item 3556): the composer's focus, as `BotNewChat`'s.
    @Environment(AppModel.self) private var model: AppModel
    /// The outbox's key of the chat the first message started.
    @State private var started: String?

    var body: some View {
        screen
            // New chat in the menu of a chat started here is a fresh empty one, here: the bot's screen already pushed this one.
            .environment(
                \.botChat,
                header.map { outer in
                    outer.with(menu: { action in
                        if case .newChat = action { started = nil } else { outer.menu(action) }
                    })
                })
    }

    @ViewBuilder private var screen: some View {
        if let key = started {
            // Named by the daemon: its own id; before that the key (the starting chat).
            let thread: String = model.startedChats[key] ?? key
            // The one chat screen from the first send (item 2025): the starting chat by its key, then, once the daemon names
            // it, the chat itself; the screen keeps its identity (the key) across the swap, so nothing is pushed or redrawn.
            ChatScreen(thread: thread, initialPanel: nil, editsFirstQueued: false, find: nil).id(key)
        } else {
            BotNewChat(botId: botId, team: nil, opened: { started = $0 }, focusesComposer: focusesComposer)
        }
    }
}

/// The helpers of a chat (plan §18), live from its view: the clocks run from their starts, Stop goes through the outbox
/// and shows "Stopping…" until the helper's status says it ended.
struct LiveAgentsSheet: View {
    let thread: String
    /// The chat is a group chat: its helpers are the team's members, and the sheet says how many work at once (item 2896).
    var members: Bool = false
    let close: @MainActor @Sendable () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.chatSwitch) private var chatSwitch: ChatSwitch?
    @State private var stopping: Set<String> = []
    /// The helper whose chat the sheet shows (item 1880: a row opens its helper's chat).
    @State private var opened: String?

    var body: some View {
        let helpers: [HelperView] = model.chat(thread)?.view?.helpers ?? []
        Group {
            if helpers.isEmpty {
                EmptyState(
                    title: String(localized: "No helpers", comment: "Helpers sheet empty state: the chat started no helper"), systemImage: "person.2",
                    detail: String(localized: "Helpers Dot starts for this chat show here.", comment: "Helpers sheet empty state detail"), actionTitle: nil, action: {})
            } else {
                SheetCard(header: members ? membersTogetherWords(helpers, stopsAsked: stopping) : nil) {
                    ForEach(helpers, id: \.runId) { helper in
                        HelperSheetRow(
                            line: helperRowLineWithStep(helperRowFacts(helper, stopsAsked: stopping), agents: model.agents),
                            open: { opened = helper.threadId },
                            stop: {
                                stopping.insert(helper.runId)
                                model.perform(.stopHelper(path: helper.stop, run: helper.runId, thread: thread))
                            })
                    }
                }
            }
        }
        .navigationDestination(item: $opened) { helperThread in
            // The helper's chat keeps its Chats entry: choosing a chat there closes this sheet and opens it on the owner's
            // screen (item 3596).
            ChatScreen(thread: helperThread, initialPanel: nil, editsFirstQueued: false, find: nil)
                .environment(\.chatSwitch, chatSwitch?.presenting(close))
                .environment(\.helperChat, helperThread)
        }
        .inspectorSheet(title: String(localized: "Helpers", comment: "Title of the sheet of a chat's helpers"), close: close)
    }
}

/// Debug builds: measures send → first event on screen (the e2e record). `-DotNextProbe <thread>` makes the chat send
/// a numbered message on each tap of the probe; the time from the send to the first transcript item of the run it
/// started is appended to `Library/Caches/dotnext-latency.txt`.
enum LatencyProbe {
    /// Sends `-DotNextProbe <count>` numbered messages, one after the other's run ended, and leaves the times to `saw`.
    @MainActor
    static func run(thread: String, model: AppModel) async {
        #if DEBUG
            let count: Int = UserDefaults.standard.integer(forKey: "DotNextProbe")
            guard count > 0 else { return }
            for number in 1...count {
                while !(model.chat(thread)?.freshness == .live
                    && model.chat(thread)?.view?.runs.contains(where: \.isActive) == false)
                {
                    try? await Task.sleep(for: .milliseconds(100))
                    if Task.isCancelled { return }
                }
                let text: String = "probe \(number) \(UUID().uuidString.prefix(6))"
                model.probeSent[text] = Date()
                await model.send(text, thread: thread, steerInto: nil, files: [], picks: .none)
                for _ in 0..<200 where model.probeSent[text] != nil { try? await Task.sleep(for: .milliseconds(100)) }
                try? await Task.sleep(for: .milliseconds(300))
            }
        #endif
    }

    @MainActor
    static func saw(items: [TranscriptItem], model: AppModel) {
        #if DEBUG
            guard !model.probeSent.isEmpty else { return }
            for (text, sent) in model.probeSent {
                // The run's own first event: its goal drawn from the stream (not the outbox's overlay, keyed "p:").
                let shown: Bool = items.contains { item in
                    if case .owner(let id, let words, nil, _) = item { return id.hasPrefix("u:") && words == text }
                    return false
                }
                guard shown else { continue }
                model.probeSent[text] = nil
                let ms: Int = Int(Date().timeIntervalSince(sent) * 1000)
                let line: String = "\(text)\t\(ms)\n"
                let file: URL = URL.cachesDirectory.appending(path: "dotnext-latency.txt")
                if let handle = try? FileHandle(forWritingTo: file) {
                    handle.seekToEndOfFile()
                    handle.write(Data(line.utf8))
                    try? handle.close()
                } else {
                    try? Data(line.utf8).write(to: file)
                }
            }
        #endif
    }
}
