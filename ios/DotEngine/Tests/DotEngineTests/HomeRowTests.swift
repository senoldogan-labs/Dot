import Foundation
import XCTest

@testable import DotEngine

/// Item 2840 (issue 1958, "Chats, Tasks and Unread are too mixed; we keep jumping between them"): a home row opens the
/// chat it describes, and says that chat's last line. The chat that needs the owner, else the unread one, else the main
/// chat or the latest.
final class HomeRowTests: XCTestCase {
    private let record: AgentRecord = AgentRecord(
        id: "scribe", name: "Scribe", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
        pausedAt: nil, refuses: nil)

    private func row(
        _ id: String, source: String = "ui", updated: Double, unread: Bool = false, lanes: [String]? = nil, asks: Int = 0, last: String = ""
    ) -> ThreadRow {
        ThreadRow(
            summary: ThreadSummary(
                id: id, title: id, source: source, createdAt: updated, updatedAt: updated, pinnedAt: nil, runCount: 1, latestRunId: "r-\(id)",
                latestStatus: "done", latestCreatedAt: updated, unread: unread, actorId: "scribe", lastMessage: last.isEmpty ? "Last of \(id)" : last,
                lastRole: "assistant", unreadTasks: lanes),
            revision: 1, asks: asks, helpers: 0, background: [])
    }

    /// A bot with `chats` (the one that moved last first, as `bots(...)` sorts them) and `main`.
    private func bot(_ chats: [ThreadRow], main: BotMain) -> Bot {
        let held: [ThreadRow] = chats.sorted { $0.summary.updatedAt > $1.summary.updatedAt }
        return Bot(
            record: record, chats: held, main: main, canStartFresh: true,
            unread: held.filter { $0.summary.hasUnread && isConversation($0.summary) }.count, asks: held.reduce(0) { $0 + $1.asks }, load: nil)
    }

    func testARowOpensTheChatThatNeedsTheOwnerNotTheMainChat() {
        // The ask is in a chat that is not the main one; the row said "Needs you" and the tap opened the main chat.
        let asking: Bot = bot([row("main", updated: 10), row("side", updated: 5, asks: 1)], main: .chat("main"))
        let chat: HomeRowChat = asking.rowChat(muted: false)
        XCTAssertEqual(chat.why, .needsYou)
        XCTAssertEqual(chat.row?.summary.id, "side")
        XCTAssertEqual(chat.thread, "side", "the tap names the chat")
        XCTAssertEqual(asking.opens?.summary.id, "main", "the main chat is still the bot's main chat")
    }

    /// Item 3907: on the list where each waiting chat has a row of its own, the bot's row says the rest of it: one wait
    /// was said on both, and both opened the one chat.
    func testBesideTheWaitingRowsABotsRowSaysTheRestOfIt() {
        let asking: Bot = bot([row("main", updated: 10), row("side", updated: 20, asks: 1)], main: .chat("main"))
        let beside: RowStand = asking.standBesideWaits(muted: false)
        XCTAssertEqual(beside.state, .rest)
        XCTAssertEqual(beside.chat, HomeRowChat(why: .main, row: asking.opens))
        XCTAssertNil(beside.chat.thread, "a tap opens the main chat")
        XCTAssertFalse(beside.marked)
        XCTAssertEqual(asking.stand(muted: false).state, .needsYou, "where no waiting row stands it says so itself")
        XCTAssertTrue(asking.stand(muted: false).marked)

        let unread: Bot = bot(
            [row("main", updated: 10), row("side", updated: 30, asks: 1), row("news", updated: 20, unread: true)], main: .chat("main"))
        XCTAssertEqual(unread.standBesideWaits(muted: false).chat.thread, "news")
        XCTAssertTrue(unread.standBesideWaits(muted: false).marked)
        XCTAssertFalse(unread.standBesideWaits(muted: true).marked, "a muted bot wears no dot")
        XCTAssertNil(unread.standBesideWaits(muted: true).chat.thread)

        // The main chat itself waits: its own row says so, and the bot's row still opens it.
        let main: Bot = bot([row("main", updated: 10, asks: 1)], main: .chat("main"))
        XCTAssertEqual(main.standBesideWaits(muted: false).state, .rest)
        XCTAssertEqual(main.standBesideWaits(muted: false).chat.row?.summary.id, "main")
    }

    func testAnAskBeatsAnUnreadChatAndTheNewestAskWins() {
        let bot: Bot = bot(
            [row("unread", updated: 30, unread: true), row("old-ask", updated: 10, asks: 1), row("new-ask", updated: 20, asks: 2)], main: .chat("old-ask"))
        XCTAssertEqual(bot.rowChat(muted: false).row?.summary.id, "new-ask")
        // A muted bot still shows its ask.
        XCTAssertEqual(bot.rowChat(muted: true).row?.summary.id, "new-ask")
    }

    func testTheUnreadChatIsOpenedWhenNothingAsks() {
        let unread: Bot = bot([row("main", updated: 10), row("other", updated: 5, unread: true, last: "Done: the report")], main: .chat("main"))
        let chat: HomeRowChat = unread.rowChat(muted: false)
        XCTAssertEqual(chat.why, .unread)
        XCTAssertEqual(chat.row?.summary.lastMessage, "Done: the report", "its preview is the unread chat's, the one the tap opens")
        XCTAssertEqual(chat.thread, "other")
    }

    func testAMutedBotPointsAtNoUnreadChat() {
        let unread: Bot = bot([row("main", updated: 10), row("other", updated: 5, unread: true)], main: .chat("main"))
        let chat: HomeRowChat = unread.rowChat(muted: true)
        XCTAssertEqual(chat.why, .main)
        XCTAssertEqual(chat.row?.summary.id, "main")
        XCTAssertNil(chat.thread, "the main chat opens as it did: the screen finds and holds it")
    }

    func testAnUnreadTasksChatIsTheUnreadChat() {
        // Item 2756: a task's unread marks its chat. Item 3126: when that one lane is the chat's only unseen thing,
        // the row still describes the chat but the tap opens the lane directly, not the parent.
        let marked: Bot = bot([row("main", updated: 10), row("chat", updated: 5, lanes: ["thr_lane"])], main: .chat("main"))
        XCTAssertEqual(marked.rowChat(muted: false).row?.summary.id, "chat")
        XCTAssertEqual(marked.rowChat(muted: false).thread, "thr_lane", "the single unseen lane opens directly")
        // Several unseen lanes: the parent opens, and its Tasks sheet is where the owner picks among them.
        let several: Bot = bot([row("main", updated: 10), row("chat", updated: 5, lanes: ["thr_one", "thr_two"])], main: .chat("main"))
        XCTAssertEqual(several.rowChat(muted: false).thread, "chat")
        // The chat itself unread as well: its own unseen end opens first, not the lane's.
        let both: Bot = bot([row("main", updated: 10), row("chat", updated: 5, unread: true, lanes: ["thr_lane"])], main: .chat("main"))
        XCTAssertEqual(both.rowChat(muted: false).thread, "chat")
        // An ask in the chat beats the lane: which of them holds the ask is not in the summary, so the parent opens.
        let asking: Bot = bot([row("main", updated: 10), row("chat", updated: 5, lanes: ["thr_lane"], asks: 1)], main: .chat("main"))
        XCTAssertEqual(asking.rowChat(muted: false).thread, "chat")
        XCTAssertEqual(singleUnseenLane(row("chat", updated: 5, lanes: ["thr_lane", "thr_lane"])), "thr_lane", "one lane named twice is one lane")
        XCTAssertNil(singleUnseenLane(row("chat", updated: 5)))
    }

    func testABotsWorkChatUnreadIsNotAConversationButItsAskIs() {
        let quiet: Bot = bot([row("main", updated: 10), row("brief", source: "schedule", updated: 20, unread: true)], main: .chat("main"))
        XCTAssertEqual(quiet.rowChat(muted: false).row?.summary.id, "main", "a schedule's unread end is not the owner's conversation")
        let asking: Bot = bot([row("main", updated: 10), row("brief", source: "schedule", updated: 20, unread: true, asks: 1)], main: .chat("main"))
        XCTAssertEqual(asking.rowChat(muted: false).row?.summary.id, "brief")
    }

    func testTheMainChatIsOpenedWhenNothingAsksOrIsUnread() {
        let main: Bot = bot([row("newer", updated: 20), row("main", updated: 10)], main: .chat("main"))
        XCTAssertEqual(main.rowChat(muted: false).why, .main)
        XCTAssertEqual(main.rowChat(muted: false).row?.summary.id, "main", "the preview is the main chat's, whatever moved last")
        // A Mac that names no main chat: the chat that moved last, as before.
        let latest: Bot = bot([row("newer", updated: 20), row("older", updated: 10)], main: .unread)
        XCTAssertEqual(latest.rowChat(muted: false).row?.summary.id, "newer")
    }

    func testAfterStartFreshTheRowIsTheEmptyChatUnlessSomethingAsks() {
        let fresh: Bot = bot([row("old", updated: 10, unread: true)], main: .none)
        let empty: HomeRowChat = fresh.rowChat(muted: true)
        XCTAssertEqual(empty.why, .empty)
        XCTAssertNil(empty.row, "no chat is described, as none is opened")
        XCTAssertNil(empty.thread)
        let asking: Bot = bot([row("old", updated: 10, asks: 1)], main: .none)
        XCTAssertEqual(asking.rowChat(muted: false).row?.summary.id, "old")
        XCTAssertEqual(bot([], main: .none).rowChat(muted: false), HomeRowChat(why: .empty, row: nil))
    }

    func testAGroupRowFollowsTheSameRule() {
        let team: TeamSummary = TeamSummary(
            record: NamedRecord(id: "team", name: "Crew", role: nil, purpose: nil), members: nil, home: nil, main: .chat("main"))
        func group(_ chats: [ThreadRow]) -> GroupChat {
            let held: [ThreadRow] = chats.sorted { $0.summary.updatedAt > $1.summary.updatedAt }
            return GroupChat(team: team, chats: held, main: .chat("main"), unread: held.filter { $0.summary.hasUnread }.count, asks: held.reduce(0) { $0 + $1.asks })
        }
        XCTAssertEqual(group([row("main", updated: 10), row("side", updated: 5, asks: 1)]).rowChat(muted: false).row?.summary.id, "side")
        XCTAssertEqual(group([row("main", updated: 10), row("side", updated: 5, unread: true)]).rowChat(muted: false).row?.summary.id, "side")
        XCTAssertEqual(group([row("main", updated: 10), row("side", updated: 5, unread: true)]).rowChat(muted: true).row?.summary.id, "main")
        XCTAssertEqual(group([row("side", source: "schedule", updated: 5, unread: true), row("main", updated: 1)]).rowChat(muted: false).row?.summary.id, "side")
    }

    func testTheUnreadListGoesBackToEveryChatWhenItEmptiesOrTheAppReturns() {
        XCTAssertTrue(staysNarrowed(unreadChats: 2, cameToFront: false))
        XCTAssertFalse(staysNarrowed(unreadChats: 0, cameToFront: false), "nothing unread: every chat")
        XCTAssertFalse(staysNarrowed(unreadChats: 2, cameToFront: true), "the app came back to the front: every chat")
    }
}
