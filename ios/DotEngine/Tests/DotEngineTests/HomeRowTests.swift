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
        _ id: String, source: String = "ui", updated: Double, unread: Bool = false, lanes: [String]? = nil, asks: Int = 0, last: String = "",
        status: String = "done", background: [BackgroundWork] = []
    ) -> ThreadRow {
        ThreadRow(
            summary: ThreadSummary(
                id: id, title: id, source: source, createdAt: updated, updatedAt: updated, pinnedAt: nil, runCount: 1, latestRunId: "r-\(id)",
                latestStatus: status, latestCreatedAt: updated, unread: unread, actorId: "scribe", lastMessage: last.isEmpty ? "Last of \(id)" : last,
                lastRole: "assistant", unreadTasks: lanes),
            revision: 1, asks: asks, helpers: 0, background: background)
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

    /// Item 4373: the chats beside the main one that wait, work or ended unseen stand as branches, strongest first; the row
    /// over them says its main chat, so nothing is said twice.
    func testLiveChatsStandAsBranchesUnderTheRowOfTheirBot() {
        let busy: Bot = bot(
            [row("main", updated: 50), row("news", updated: 40, unread: true), row("asks", updated: 10, asks: 1), row("old", updated: 5)], main: .chat("main"))
        let branches: HomeBranches = busy.branches(muted: false)
        XCTAssertEqual(branches.shown.map(\.summary.id), ["asks", "news"])
        XCTAssertEqual(branches.more, 1, "the old chat; the main one is the row itself")
        XCTAssertEqual(busy.standOnHome(muted: false).state, .rest)
        XCTAssertEqual(busy.standOnHome(muted: false).chat.row?.summary.id, "main")
        XCTAssertNil(busy.standOnHome(muted: false).chat.thread, "a tap opens the main chat")
        XCTAssertFalse(busy.standOnHome(muted: false).marked)
        XCTAssertFalse(busy.standOnHome(muted: true).marked)
        XCTAssertEqual(busy.branches(muted: true).shown.map(\.summary.id), ["asks"], "a muted bot's unread is no branch, what waits is")
    }

    func testTheRowSaysItselfWhatItsMainChatAloneHolds() {
        let main: Bot = bot([row("main", updated: 10, unread: true), row("old", updated: 5)], main: .chat("main"))
        XCTAssertTrue(main.branches(muted: false).shown.isEmpty)
        XCTAssertEqual(main.branches(muted: false).more, 1, "the older chat is available even when only the main one is live")
        XCTAssertTrue(main.standOnHome(muted: false).marked)
        let waits: Bot = bot([row("main", updated: 10, asks: 1)], main: .chat("main"))
        XCTAssertEqual(waits.branches(muted: false).shown.map(\.summary.id), ["main"], "what waits on the owner is always a branch")
        XCTAssertEqual(waits.standOnHome(muted: false).state, .rest, "and is said once")
        XCTAssertEqual(waits.stand(muted: false).state, .needsYou, "where no branch stands, in the search, the row says so itself")
        XCTAssertTrue(waits.stand(muted: false).marked)
        let quiet: Bot = bot([row("main", updated: 10), row("old", updated: 5)], main: .chat("main"))
        XCTAssertTrue(quiet.branches(muted: false).shown.isEmpty)
        XCTAssertEqual(quiet.branches(muted: false).more, 1, "even a quiet bot can unfold its other chats")
        XCTAssertEqual(bot([row("main", updated: 10)], main: .chat("main")).branches(muted: false), .none)
        let left: Bot = bot([row("side", updated: 10, unread: true)], main: .none)
        XCTAssertEqual(left.branches(muted: false).shown.map(\.summary.id), ["side"], "with no main chat the live one is a branch")
        XCTAssertEqual(left.standOnHome(muted: false).chat.why, .empty)
    }

    /// Item 4414: Dot's row said Working and none of the chats under it did, as the one at work was its main chat.
    func testAMainChatAtWorkBesideOthersIsNamed() {
        let busy: Bot = bot([row("main", updated: 10, status: "running"), row("stopped", updated: 9, status: "cancelled")], main: .chat("main"))
        XCTAssertEqual(busy.branches(muted: false).shown.map(\.summary.id), ["main"])
        XCTAssertEqual(busy.branches(muted: false).remaining.map(\.summary.id), ["stopped"])
        XCTAssertEqual(busy.standOnHome(muted: false).state, .rest, "and is said once")
        let alone: Bot = bot([row("main", updated: 10, status: "running")], main: .chat("main"))
        XCTAssertEqual(alone.branches(muted: false), .none, "with no other chat the row says it")
        XCTAssertEqual(alone.standOnHome(muted: false).state, .working)
        let command: BackgroundWork = BackgroundWork(kind: "command", id: "t1", title: "npm run build", command: "npm run build", startedAt: 1)
        let waits: Bot = bot([row("main", updated: 10, background: [command]), row("old", updated: 5)], main: .chat("main"))
        XCTAssertTrue(waits.branches(muted: false).shown.isEmpty, "what only waits on the background is said by the row")
        XCTAssertEqual(waits.standOnHome(muted: false).state, .waiting("npm run build"))
    }

    func testThreeBranchesStandAndTheRestIsCounted() {
        let many: Bot = bot((1...5).map { row("n\($0)", updated: Double($0), unread: true) } + [row("main", updated: 9)], main: .chat("main"))
        XCTAssertEqual(many.branches(muted: false).shown.map(\.summary.id), ["n5", "n4", "n3"])
        XCTAssertEqual(many.branches(muted: false).more, 2)
        XCTAssertEqual(many.branches(muted: false).remaining.map(\.summary.id), ["n2", "n1"])
        let asks: Bot = bot((1...4).map { row("a\($0)", updated: Double($0), asks: 1) } + [row("news", updated: 8, unread: true), row("main", updated: 9)], main: .chat("main"))
        XCTAssertEqual(asks.branches(muted: false).shown.map(\.summary.id), ["a4", "a3", "a2", "a1"], "all that wait on the owner stand")
        XCTAssertEqual(asks.branches(muted: false).more, 1)
    }

    /// Item 4374: the name over a chat offers the live chats, then the latest, and always the open one.
    func testTheNameOfAChatOffersTheLiveChatsThenTheLatest() {
        let chats: [ThreadRow] = [row("a", updated: 9), row("b", updated: 8), row("asks", updated: 7, asks: 1), row("c", updated: 6), row("open", updated: 1)]
        XCTAssertEqual(switchChats(chats, open: "open", group: false, most: 4).map(\.summary.id), ["asks", "a", "b", "open"])
        XCTAssertEqual(switchChats(chats, open: nil, group: false, most: 3).map(\.summary.id), ["asks", "a", "b"])
        XCTAssertEqual(switchChats(chats, open: "a", group: false, most: 9).count, 5)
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
        // Item 2756: a task's unread marks its chat. Item 4046: the tap opens that chat, where the task stands.
        for row: ThreadRow in [
            row("chat", updated: 5, lanes: ["thr_lane"]), row("chat", updated: 5, lanes: ["thr_one", "thr_two"]),
            row("chat", updated: 5, unread: true, lanes: ["thr_lane"]), row("chat", updated: 5, lanes: ["thr_lane"], asks: 1),
        ] {
            let marked: Bot = bot([self.row("main", updated: 10), row], main: .chat("main"))
            XCTAssertEqual(marked.rowChat(muted: false).row?.summary.id, "chat")
            XCTAssertEqual(marked.rowChat(muted: false).thread, "chat", "never a task")
        }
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
