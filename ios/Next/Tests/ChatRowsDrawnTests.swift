import SwiftUI
import XCTest

@testable import DotEngine
@testable import DotNext

/// Which rows a change of an open chat draws (item 4457). Each word, step and tick drew every row in sight with the whole
/// screen; now each draws the row it changes, in a short chat and in a long one, and a word does not draw the screen.
@MainActor
final class ChatRowsDrawnTests: XCTestCase {
    private static let thread: String = "thr_rows"
    private static let run: String = "run_now"
    private let kept: Any? = UserDefaults.standard.object(forKey: PrefKey.responseStreaming)

    override func setUp() async throws { UserDefaults.standard.set(true, forKey: PrefKey.responseStreaming) }

    override func tearDown() async throws {
        UserDefaults.standard.set(kept, forKey: PrefKey.responseStreaming)
        RowMeter.drawn = nil
    }

    /// Below iOS 27 it is left out: on GitHub's iOS 26 simulator the chat it opens never answered again (run 52960984747 stood
    /// in it for 54 minutes, and the rest of its part never ran), as chats there do under the UI tests too (item 2355).
    func testAWordAStepAndATickEachDrawTheirOwnRow() throws {
        guard #available(iOS 27, *) else { throw XCTSkip("a chat freezes on the iOS 26 simulator, item 2355") }
        for rows in [20, 500] {
            var chat: ChatProjection = chat(replies: rows)
            let model: AppModel = AppModel()
            show(chat, in: model)
            let window: UIWindow = try window(of: model)
            defer { window.isHidden = true }
            var at: Int = 10_000

            /// The rows drawn for `frame`, and "screen" when the whole screen was.
            func drawn(for frame: (kind: String, data: [String: JSONValue])) -> Set<String> {
                at += 1
                let live: Bool = frame.kind == "delta"
                let event: EventRecord = EventRecord(id: live ? 0 : at, runId: Self.run, ts: Double(at), kind: frame.kind, data: frame.data)
                chat = ChatReducer.frame(chat, live ? .delta(event) : .event(event), connection: chat.marks.connection).0
                RowMeter.drawn = [:]
                show(chat, in: model)
                settle()
                return Set(RowMeter.drawn.map { Array($0.keys) } ?? [])
            }
            func word(_ text: String) -> (String, [String: JSONValue]) { ("delta", ["kind": .string("text"), "text": .string(text), "step": .int(900)]) }

            XCTAssertEqual(drawn(for: ("run_started", [:])), ["screen", "u:\(Self.run)"], "\(rows) rows: the ticks of the message")
            XCTAssertEqual(drawn(for: word("The third ")), ["screen", "w:\(Self.run)"], "\(rows) rows: the first word")
            XCTAssertEqual(drawn(for: word("list ")), ["w:\(Self.run)"], "\(rows) rows: one more word")
            XCTAssertEqual(drawn(for: word("is clean.")), ["w:\(Self.run)"], "\(rows) rows: and one more")
            let reply: Set<String> = drawn(for: ("assistant", ["text": .string("The third list is clean."), "step": .int(900)]))
            XCTAssertEqual(reply, ["screen", "w:\(Self.run)", "a:\(at)"], "\(rows) rows: the reply they became, as their own row goes")
            let call: [String: JSONValue] = ["call_id": .string("c"), "tool": .string("read_file"), "args": .object(["path": .string("/tmp/list.csv")])]
            XCTAssertEqual(drawn(for: ("tool_call", call)), ["screen"], "\(rows) rows: a step that is hidden")
            let ended: Set<String> = drawn(for: ("run_finished", ["status": .string("done"), "result": .string("The third list is clean.")]))
            XCTAssertEqual(ended.filter { $0.hasPrefix("a:") }, [], "\(rows) rows: the end of the run, beside its own answer")
        }
    }

    /// Item 4480: what the + menu offers is asked as it opens. A chat that opened asked the system for it eleven times.
    func testAChatThatOpensAsksNothingForItsMenu() throws {
        guard #available(iOS 27, *) else { throw XCTSkip("a chat freezes on the iOS 26 simulator, item 2355") }
        let question: Selector = #selector(UIImagePickerController.isSourceTypeAvailable(_:))
        let method: Method = try XCTUnwrap(class_getClassMethod(UIImagePickerController.self, question))
        var asked: Int = 0
        let answer: @convention(block) (AnyObject, Int) -> Bool = { _, _ in
            asked += 1
            return false
        }
        let kept: IMP = method_setImplementation(method, imp_implementationWithBlock(answer))
        defer { method_setImplementation(method, kept) }
        let model: AppModel = AppModel()
        show(chat(replies: 20), in: model)
        try window(of: model).isHidden = true
        XCTAssertEqual(asked, 0)
    }

    /// A chat of `replies` lines of Dot's in an ended run, and a message whose run has not started.
    private func chat(replies: Int) -> ChatProjection {
        func record(_ id: String, goal: String, status: String, at: Double) -> RunRecord {
            RunRecord(
                id: id, threadId: Self.thread, goal: goal, mode: "task", model: "m", status: status, createdAt: at,
                finishedAt: status == "done" ? at + 1 : nil, result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil,
                approvals: nil, followsReaction: nil)
        }
        let runs: [RunRecord] = [
            record("run_before", goal: "Compare the lists", status: "done", at: 1), record(Self.run, goal: "And the third one?", status: "queued", at: 9_000),
        ]
        let view: ThreadView = ThreadView(
            revision: 1, thread: ThreadRecord(id: Self.thread, title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: runs, older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [], reactions: [],
            drafts: [])
        let said: [EventRecord] = (1...replies).map { step in
            EventRecord(
                id: step, runId: "run_before", ts: Double(step), kind: "assistant",
                data: ["text": .string("Line \(step) of the **list** is paid."), "step": .int(step)])
        }
        let queued: EventRecord = EventRecord(id: 9_000, runId: Self.run, ts: 9_000, kind: "run_queued", data: ["goal": .string("And the third one?")])
        return ChatProjection.drawn(view: view, events: said + [queued], freshness: .live)
    }

    private func show(_ chat: ChatProjection, in model: AppModel) {
        var snapshot: EngineSnapshot = .empty
        snapshot.chats = [Self.thread: chat]
        model.showFixture(snapshot, mac: "Mac", teams: nil)
    }

    private func window(of model: AppModel) throws -> UIWindow {
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(
            rootView: NavigationStack { ChatScreen(thread: Self.thread, initialPanel: nil, editsFirstQueued: false, find: nil) }.environment(model))
        RowMeter.drawn = [:]
        window.makeKeyAndVisible()
        settle()
        return window
    }

    /// Goes on once something was drawn and then nothing for 0.8 s, which is longer than the passes of the follow at the
    /// chat's end take: on a busy Mac a fixed wait took what the change before it drew for this one's. Ten seconds at most.
    private func settle() {
        let limit: Date = Date(timeIntervalSinceNow: 10)
        var last: (drawn: [String: Int]?, at: Date) = (RowMeter.drawn, Date())
        while RowMeter.drawn == [:] || Date().timeIntervalSince(last.at) < 0.8, Date() < limit {
            RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.1))
            if RowMeter.drawn != last.drawn { last = (RowMeter.drawn, Date()) }
        }
    }
}
