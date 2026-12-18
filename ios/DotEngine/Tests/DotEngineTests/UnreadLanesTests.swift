import Foundation
import XCTest

@testable import DotEngine

/// Item 2756 (the owner's report of 2026-12-07): a task's unread shows on its chat, opening the task is what clears it,
/// a work chat's ask is listed where it is counted, and the unread count with one chat opens that chat.
final class UnreadLanesTests: XCTestCase {
    private let dot: AgentRecord = AgentRecord(
        id: "dot", name: "Dot", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
        pausedAt: nil, refuses: nil)

    private func row(_ id: String, source: String, updated: Double, unread: Bool, lanes: [String]?, asks: Int, status: String = "done") -> ThreadRow {
        ThreadRow(
            summary: ThreadSummary(
                id: id, title: id, source: source, createdAt: updated, updatedAt: updated, pinnedAt: nil, runCount: 1, latestRunId: "r-\(id)",
                latestStatus: status, latestCreatedAt: updated, unread: unread, actorId: nil, lastMessage: "Done", lastRole: "assistant",
                unreadTasks: lanes),
            revision: 1, asks: asks, helpers: 0, background: [])
    }

    private func dotBot(_ rows: [ThreadRow]) -> Bot {
        bots(agents: [], rows: rows, pinned: [], fallbackDot: dot, gone: [], teams: [])[0]
    }

    func testMenuUsesTheSameUnreadStateThatHomeCounts() {
        func choice(_ unread: Bool, _ lanes: [String], _ status: String) -> ChatReadMark? {
            chatReadMark(row("chat", source: "ui", updated: 1, unread: unread, lanes: lanes, asks: 0, status: status).summary)
        }
        XCTAssertEqual(choice(false, ["lane"], "running"), .read(["lane"]))
        XCTAssertEqual(choice(true, ["lane"], "done"), .read(["lane", "chat"]))
        for status in ["done", "failed", "cancelled"] {
            XCTAssertEqual(choice(false, [], status), .unread("chat"))
        }
        for status in ["running", "queued", "blocked", "ending", "new-status"] {
            XCTAssertNil(choice(false, [], status))
        }
    }

    func testAnUnreadLaneMarksItsChatUntilTheLaneIsSeen() throws {
        let decoded: ThreadSummary = try JSONDecoder().decode(
            ThreadSummary.self,
            from: Data(
                """
                {"id": "thr_chat", "title": "Merhaba", "source": "ui", "created_at": 1, "updated_at": 2, "pinned_at": null,
                 "run_count": 1, "latest_run_id": "run_1", "latest_status": "done", "latest_created_at": 1, "unread": false,
                 "actor_id": null, "last_message": "Hi", "last_role": "assistant", "unread_tasks": ["thr_lane"]}
                """.utf8))
        XCTAssertEqual(decoded.unreadTasks, ["thr_lane"])
        XCTAssertTrue(decoded.hasUnread, "the chat itself was seen; its task was not")

        let lane: ThreadRow = row("thr_chat", source: "ui", updated: 10, unread: false, lanes: ["thr_lane"], asks: 0)
        let before: Bot = dotBot([lane])
        XCTAssertEqual(before.unread, 1, "Dot's mark counts the chat whose task ended unseen")
        XCTAssertEqual(chatStand(lane), .unread, "and the chat's row in the Chats sheet says so: the mark and the sheet agree")
        XCTAssertEqual(botChatRows(before.chats, open: "other").map(\.stand), [.unread])
        XCTAssertEqual(unreadChats(bots: [before], groups: [], muted: [], except: nil).map(\.id), ["thr_chat"])

        let seen: ThreadRow = row("thr_chat", source: "ui", updated: 10, unread: false, lanes: [], asks: 0)
        let after: Bot = dotBot([seen])
        XCTAssertEqual(after.unread, 0, "once the lane is seen, nothing of the chat counts")
        XCTAssertEqual(chatStand(seen), .rest)
        XCTAssertTrue(unreadChats(bots: [after], groups: [], muted: [], except: nil).isEmpty)
    }

    func testTheOpenLaneWithAnUnseenEndIsMarkedSeen() {
        let thread: ThreadRecord = ThreadRecord(
            id: "thr_lane", title: "Lane", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil, laneOf: "thr_chat")
        func view(unread: Bool?) -> ThreadView {
            var view: ThreadView = ThreadView(
                revision: 3, thread: thread, summary: nil, runs: [], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
                queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
                reactions: [], drafts: [])
            view.tasks = TasksView(
                chatId: "thr_chat", chatTitle: "Chat", cap: 3,
                tasks: [
                    ChatTaskView(threadId: "thr_chat", title: "Chat", runId: "run_1", status: "done", state: "ended", own: true, unread: false, agentId: nil, agentName: nil),
                    ChatTaskView(threadId: "thr_lane", title: "Lane", runId: "run_2", status: "done", state: "ended", own: false, unread: unread, agentId: nil, agentName: nil),
                ])
            return view
        }
        XCTAssertEqual(laneToMarkSeen(view(unread: true)), "thr_lane")
        XCTAssertNil(laneToMarkSeen(view(unread: false)), "a lane already seen is not marked again")
        XCTAssertNil(laneToMarkSeen(view(unread: nil)), "an older daemon says nothing of it")
        XCTAssertEqual(unreadTaskCount(view(unread: true).tasks), 1)
        XCTAssertEqual(capsuleTaskCount(view(unread: true).tasks), 1, "an ended task unseen keeps the capsule's way to it")
        XCTAssertEqual(capsuleTaskCount(view(unread: false).tasks), 0)
    }

    /// The owner's database of 2026-12-07: Dot's face wore the mark for a schedule's question ("Morning brief", a left
    /// ask), a chat of Dot's own work the Chats sheet left out.
    func testAWorkChatsAskIsListedWhereItIsCounted() {
        let brief: ThreadRow = row("thr_brief", source: "schedule", updated: 20, unread: true, lanes: [], asks: 1)
        let quiet: ThreadRow = row("thr_initiative", source: "initiative", updated: 30, unread: true, lanes: [], asks: 0)
        let built: Bot = dotBot([brief, quiet])
        XCTAssertEqual(built.unread, 0, "a work chat's unread end is not the owner's conversation")
        XCTAssertEqual(built.asks, 1)
        XCTAssertEqual(botChatRows(built.chats, open: "other").map(\.id), ["thr_brief"], "the chat whose ask lights the mark is in the sheet")
        XCTAssertEqual(unreadChats(bots: [built], groups: [], muted: [], except: nil).map(\.id), ["thr_brief"])
    }

    func testTheUnreadCountWithOneChatOpensIt() {
        let one: ThreadRow = row("thr_one", source: "ui", updated: 10, unread: true, lanes: [], asks: 0)
        let two: ThreadRow = row("thr_two", source: "ui", updated: 20, unread: false, lanes: ["thr_lane"], asks: 0)
        let open: ThreadRow = row("thr_open", source: "ui", updated: 30, unread: true, lanes: [], asks: 0)

        let single: [UnreadChat] = unreadChats(bots: [dotBot([one, open])], groups: [], muted: [], except: "thr_open")
        XCTAssertEqual(unreadTap(single), .open(UnreadChat(owner: "dot", row: one)), "the chat on screen is not counted; the one left opens")

        let several: [UnreadChat] = unreadChats(bots: [dotBot([one, two, open])], groups: [], muted: [], except: "thr_open")
        XCTAssertEqual(several.map(\.id), ["thr_two", "thr_one"], "the one that moved last first")
        XCTAssertEqual(unreadTap(several), .list)

        XCTAssertTrue(unreadChats(bots: [dotBot([one])], groups: [], muted: ["dot"], except: nil).isEmpty, "a muted bot's chats are not counted")
    }
}
