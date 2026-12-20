import Foundation
import XCTest

@testable import DotEngine

/// The chats the switcher under a chat's header offers (item 2241) and the bot's chats sheet lists (item 2722).
final class ChatSwitcherTests: XCTestCase {
    private func helper(_ run: String, thread: String, agent: String?, status: String, started: Double, parent: String) -> HelperView {
        HelperView(
            runId: run, parentRunId: parent, threadId: thread, agentId: agent, title: "Part \(thread)", status: status, startedAt: started,
            finishedAt: nil, provider: "dot", model: "m", effort: nil, step: nil, blocking: true, stop: "/api/runs/\(run)/cancel")
    }

    private func listed(_ id: String, status: String = "done", asks: Int = 0, updated: Double, unread: Bool = false, source: String = "phone", hidden: Double? = nil)
        -> ThreadRow
    {
        ThreadRow(
            summary: ThreadSummary(
                id: id, title: "Chat \(id)", source: source, createdAt: 1, updatedAt: updated, pinnedAt: nil, runCount: 1, latestRunId: "r-\(id)",
                latestStatus: status, latestCreatedAt: 1, unread: unread, actorId: nil, lastMessage: "", lastRole: "assistant", hiddenAt: hidden),
            revision: 1, asks: asks, helpers: 0, background: nil)
    }

    func testTheChatsSheetListsEveryChatAtWorkFirstThenUnreadThenTheRestByLatestMove() {
        let rows: [ThreadRow] = [
            listed("old", updated: 1),
            listed("open", updated: 2),
            listed("unread", updated: 3, unread: true),
            listed("work", status: "running", updated: 4),
            listed("ask", asks: 1, updated: 5),
            listed("newer", updated: 6),
        ]
        let chats: [BotChatRow] = botChatRows(rows, open: "open", group: false, muted: false)
        XCTAssertEqual(chats.map(\.id), ["ask", "work", "unread", "newer", "open", "old"], "waits for you, works, unread, then the rest newest first")
        XCTAssertEqual(chats.map(\.stand), [.needsYou, .working, .unread, .rest, .rest, .rest])
        XCTAssertEqual(chats.filter(\.current).map(\.id), ["open"])
    }

    func testTheChatsSheetLeavesOutWhatIsNoConversationAndWhatIsHiddenButTheOpenChat() {
        let rows: [ThreadRow] = [
            listed("talk", updated: 1),
            listed("review", updated: 2, source: "review"),
            listed("hidden", updated: 3, hidden: 9),
            listed("open", updated: 4, source: "schedule"),
        ]
        XCTAssertEqual(botChatRows(rows, open: "open", group: false, muted: false).map(\.id), ["open", "talk"])
        XCTAssertEqual(botChatRows([], open: "open", group: false, muted: false), [])
    }

    /// Item 3080 (issue 1958, findings 4 and 15): the Chats button counts unread as the home's mark and the back
    /// button's number do (item 2843). A muted bot's unread chat is not counted, its ask is; a group's chats all
    /// count, a work source's among them, where a bot's own work does not; and a chat whose newest run is blocked
    /// is listed where it is counted, asks counted or not.
    func testTheChatsSheetCountsUnreadAsTheHomeDoes() {
        let rows: [ThreadRow] = [
            listed("open", updated: 1),
            listed("unread", updated: 2, unread: true),
            listed("ask", asks: 1, updated: 3),
            listed("blocked", status: "blocked", updated: 4, source: "schedule"),
            listed("work", updated: 5, unread: true, source: "schedule"),
        ]
        XCTAssertEqual(
            botChatRows(rows, open: "open", group: false, muted: false).map(\.id), ["blocked", "ask", "unread", "open"],
            "a blocked work chat is listed; a work chat only unread is not a bot's conversation")
        XCTAssertEqual(otherChatsAttention(botChatRows(rows, open: "open", group: false, muted: false)), 3)
        XCTAssertEqual(
            botChatRows(rows, open: "open", group: false, muted: true).map(\.stand), [.needsYou, .needsYou, .rest, .rest],
            "muted: the unread chat stands at rest, the asks still wait")
        XCTAssertEqual(otherChatsAttention(botChatRows(rows, open: "open", group: false, muted: true)), 2, "muted: only the asks count")
        XCTAssertEqual(
            botChatRows(rows, open: "open", group: true, muted: false).map(\.id), ["blocked", "ask", "work", "unread", "open"],
            "a group's chats all count, a work source's among them")
        XCTAssertEqual(
            botChatRows(rows, open: "open", group: true, muted: false).map(\.stand), [.needsYou, .needsYou, .unread, .unread, .rest])
        XCTAssertEqual(otherChatsAttention(botChatRows(rows, open: "open", group: true, muted: true)), 2)
    }

    func testTheChatsButtonCountsTheOtherChatsAtWorkOrUnread() {
        let rows: [ThreadRow] = [
            listed("open", status: "running", updated: 1), listed("work", status: "running", updated: 2),
            listed("unread", updated: 3, unread: true), listed("rest", updated: 4),
        ]
        XCTAssertEqual(otherChatsAttention(botChatRows(rows, open: "open", group: false, muted: false)), 2, "the open chat is not counted, nor one at rest")
        XCTAssertEqual(otherChatsAttention(botChatRows([listed("open", updated: 1), listed("rest", updated: 2)], open: "open", group: false, muted: false)), 0)
    }

    /// Item 3596 (findings 7 and 13): the Chats entry stands on the owner's screen, on a task pushed over it and in a
    /// helper's sheet, counting the owner's other chats exactly as the owner's screen counts them; nowhere else, and
    /// not while the owner has no other chat to go to. A group's chats all count, as its sheet lists them.
    func testTheChatsEntryStandsOnAPushedTaskAndAHelperCountingAsTheOwnersScreen() {
        let rows: [ThreadRow] = [
            listed("open", status: "running", updated: 1), listed("work", status: "running", updated: 2),
            listed("unread", updated: 3, unread: true), listed("rest", updated: 4),
        ]
        XCTAssertEqual(chatsEntryPlace(open: "open", thread: "open", pushedFrom: nil, helperCurrent: nil), .ownerScreen)
        XCTAssertEqual(chatsEntryPlace(open: "open", thread: "lane", pushedFrom: "open", helperCurrent: nil), .pushedTask)
        XCTAssertEqual(chatsEntryPlace(open: "open", thread: "helper", pushedFrom: nil, helperCurrent: "helper"), .helperSheet)
        XCTAssertEqual(
            chatsEntryPlace(open: "open", thread: "helper", pushedFrom: "open", helperCurrent: "helper"), .helperSheet,
            "a helper's sheet over a pushed task is the sheet")
        XCTAssertEqual(chatsEntryPlace(open: "open", thread: "elsewhere", pushedFrom: nil, helperCurrent: nil), .elsewhere)
        XCTAssertEqual(chatsEntryPlace(open: nil, thread: "lane", pushedFrom: "open", helperCurrent: nil), .elsewhere, "no owner on screen, no entry")
        for place in [ChatsEntryPlace.ownerScreen, .pushedTask, .helperSheet] {
            XCTAssertEqual(
                chatsEntryCount(place: place, ownerChats: rows, open: "open", group: false, muted: false), 2,
                "\(place): the open chat at work is not counted, as on the owner's screen")
        }
        XCTAssertNil(chatsEntryCount(place: .elsewhere, ownerChats: rows, open: "open", group: false, muted: false))
        XCTAssertNil(
            chatsEntryCount(place: .pushedTask, ownerChats: [listed("open", updated: 1)], open: "open", group: false, muted: false),
            "no other chat to go to")
        let groupRows: [ThreadRow] = [listed("open", updated: 1), listed("work", updated: 2, unread: true, source: "schedule")]
        XCTAssertEqual(chatsEntryCount(place: .helperSheet, ownerChats: groupRows, open: "open", group: true, muted: false), 1, "a group's work chat counts")
        XCTAssertNil(chatsEntryCount(place: .helperSheet, ownerChats: groupRows, open: "open", group: false, muted: false), "a bot's own work is no chat to go to")
    }

    func testTheHelpersOfTheNewestRunAreOfferedEachChatOnceInTheOrderTheyStarted() {
        let helpers: [HelperView] = [
            helper("h3", thread: "t-sales", agent: "sales", status: "blocked", started: 3, parent: "r2"),
            helper("h1", thread: "t-hunter", agent: "hunter", status: "done", started: 1, parent: "r2"),
            helper("h0", thread: "t-older", agent: nil, status: "running", started: 0, parent: "r1"),
            helper("h4", thread: "t-hunter", agent: "hunter", status: "running", started: 4, parent: "r2"),
        ]
        let chats: [SwitchChat] = helperSwitchChats(helpers, run: "r2")
        XCTAssertEqual(chats.map(\.id), ["t-hunter", "t-sales"], "an older run's helper is left out; a chat a second helper worked in is one chip")
        XCTAssertEqual(chats.map(\.mark), [.working, .needsYou], "a chat is marked as its newest helper stands")
        XCTAssertEqual(chats.map(\.agentId), ["hunter", "sales"])
        XCTAssertEqual(chats.map(\.title), ["Part t-hunter", "Part t-sales"].map(shortTitle), "the helper's short title, as its row says it")
    }

    /// Item 2760 (the owner's shot of 2026-12-07: two chips read "Work order"): a bot's chip says the bot's name the daemon
    /// sent; a plain helper's its short title.
    func testABotsChipSaysItsNameNotWorkOrder() {
        func order(_ run: String, thread: String, name: String?) -> HelperView {
            HelperView(
                runId: run, parentRunId: "r1", threadId: thread, agentId: name == nil ? nil : "agent_\(run)", agentName: name,
                title: "Work order: Draw the cover", status: "running", startedAt: 1, finishedAt: nil, provider: "anthropic",
                model: "claude-sonnet-5-5", effort: "high", step: nil, blocking: true, stop: "")
        }
        let chats: [SwitchChat] = helperSwitchChats(
            [order("h1", thread: "t1", name: "Sitcom Writer-Director"), order("h2", thread: "t2", name: nil)], run: "r1")
        XCTAssertEqual(chats.map(\.title), ["Sitcom Writer-Director", shortTitle("Work order: Draw the cover")])
    }

    func testOneHelperOrNoRunOffersNoSwitcher() {
        let one: [HelperView] = [helper("h1", thread: "t1", agent: nil, status: "running", started: 1, parent: "r1")]
        XCTAssertEqual(helperSwitchChats(one, run: "r1"), [])
        XCTAssertEqual(helperSwitchChats(one, run: nil), [])
    }
}
