import DotEngine
import SwiftUI

/// The chat screen made once, unseen, soon after launch (item 2637), so that the owner's first chat opens as fast as the
/// ones after it. The first open after launch blocked the main thread for 700 ms on the iPhone 17 Pro simulator against
/// about 110 ms for the next ones: the Swift runtime made the screen's view types the first time (their metadata and
/// their conformances, which it finds by a walk of every conformance of the app and its frameworks), and SwiftUI built
/// its caches of their layouts and fonts. Neither depends on the chat: a small chat drawn with the screen's own views
/// makes them all, and they stay made for the app's life.
///
/// The warm-up draws `WarmChat` from a model of its own (`AppModel.drawing(_:)`: no engine, nothing kept), in a navigation
/// stack the size of the screen, transparent, untouchable and out of the accessibility tree, then lets it go. It waits
/// for the launch's first frame and half a second more, so it never delays what the owner first sees, and draws the chat
/// in three stages a fifth of a second apart, so that the list stays smooth meanwhile. A chat that opens before it is
/// through ends it (item 4335): that screen made everything itself.
struct ChatWarmUp: View {
    /// Whether this launch warms the chat screen up (`wanted(_:)`).
    let wanted: Bool
    /// Whether the app's shell stands: the half second is counted from there, so that the chat a launch opens with it is on
    /// the screen before and ends the warm-up (item 4483).
    let shellStands: Bool
    @State private var model: AppModel?

    var body: some View {
        ZStack {
            if let model {
                NavigationStack { ChatScreen(thread: WarmChat.thread, initialPanel: nil, editsFirstQueued: false, find: nil) }
                    .environment(model)
                    .environment(\.botChat, WarmChat.header)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .opacity(0)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
        .task(id: shellStands) {
            guard wanted, ChatWarmUp.state == .waiting else {
                ChatWarmUp.state = .done
                return
            }
            guard shellStands else { return }
            ChatWarmUp.state = .warming
            do {
                try await Task.sleep(for: Self.afterLaunch)
            } catch {
                // The root went away (the scene closed) before the warm-up began.
                ChatWarmUp.state = .done
                return
            }
            // A chat opened meanwhile: the launch's last chat, a notification's or a tap's.
            guard ChatWarmUp.state == .warming else { return }
            // The open check (`-DotNextOpenMeter N`) measures the warm-up as it measures an open, from the unseen chat's
            // making to the main thread's rest after it was let go.
            let metered: Bool = OpenMeter.rounds > 0
            if metered { OpenMeter.shared.begin() }
            // In stages, each drawn on a frame of its own, so that no stage holds the main thread for long: the screen with its
            // composer, then an answer, then every kind of row. A cancelled sleep (the root went away) lets the chat go at once.
            for stage in WarmChat.stages(now: Date().timeIntervalSince1970) {
                guard ChatWarmUp.state == .warming else { break }
                model = AppModel.drawing(stage)
                do { try await Task.sleep(for: Self.stage) } catch { break }
            }
            model = nil
            if metered { OpenMeter.write("warm-up " + (await OpenMeter.shared.settled(round: 0)), to: "dotnext-open.txt") }
            ChatWarmUp.state = .done
        }
    }

    /// How long after the launch's first frame the warm-up begins.
    static let afterLaunch: Duration = .milliseconds(500)
    /// How long each stage of the unseen chat stays drawn: its layout, the follow's first passes to the end.
    static let stage: Duration = .milliseconds(200)

    enum WarmUpState {
        case waiting
        case warming
        case done
    }

    /// Where the warm-up is; the open check waits for `done` before its first open (`OpenMeterRoot`).
    @MainActor static var state: WarmUpState = .waiting

    /// A chat screen of `thread` appeared: any but the warm-up's own has made what the warm-up would, so it is done.
    @MainActor static func chatAppeared(_ thread: String) {
        if thread != WarmChat.thread { state = .done }
    }

    /// Whether a launch warms the chat screen up: one that starts on the home, where a chat is a tap away, and the open
    /// check's root. A chat that opens before the warm-up is through ends it (`chatAppeared(_:)`). Debug builds skip it
    /// with `-DotNextWarmUp NO`, to measure an open without it.
    static func wanted(_ launch: LaunchOptions, _ defaults: UserDefaults) -> Bool {
        #if DEBUG
            if defaults.object(forKey: "DotNextWarmUp") != nil, !defaults.bool(forKey: "DotNextWarmUp") { return false }
        #endif
        switch launch.scene {
        case nil, .home: return true
        case .liveChat: return false
        #if DEBUG
            case .chatFixture: return OpenMeter.rounds > 0
            case .gallery, .sampleChat, .settingsFixture, .reportSent, .botProfile, .botDeletion, .library, .macScreen, .runScreen, .watchToolbar: return false
        #endif
        }
    }
}

/// The chat the warm-up draws: two runs whose rows are of the kinds a chat shows most (the owner's message, Dot's first
/// words and thoughts, commands, edits, reads and writes of files, a helper, a steer, an answer in markdown with a list,
/// a table, code and a quote, a run that failed).
enum WarmChat {
    static let thread: String = "thr_warm_up"

    /// A real chat with Dot draws the bot toolbar and its mascot. A plain chat leaves their first
    /// layout and font work for the owner's first tap. The hidden header has no live actions.
    @MainActor static let header: BotChat = BotChat(
        record: AppModel.fallbackDot, team: nil, back: {},
        openProfile: {}, menu: { _ in }, freshOffer: nil, switching: nil)

    /// The chat in the warm-up's stages: no row (the screen and its composer), the first run's message and answer, the
    /// whole chat.
    static func stages(now: Double) -> [ChatProjection] {
        let all: [EventRecord] = events(now: now)
        let answered: [EventRecord] = all.filter { $0.runId == "run_w1" && ["run_queued", "run_started", "first_words", "run_finished"].contains($0.kind) }
        return [
            ChatProjection.drawn(view: view(now: now, runs: []), events: [], freshness: .live),
            ChatProjection.drawn(view: view(now: now, runs: [record("run_w1", status: "done", start: now - 600)]), events: answered, freshness: .live),
            ChatProjection.drawn(
                view: view(now: now, runs: [record("run_w1", status: "done", start: now - 600), record("run_w2", status: "failed", start: now - 300)]),
                events: all, freshness: .live),
        ]
    }

    /// The chat's view with `runs`, the records of its runs as the daemon writes them.
    private static func view(now: Double, runs: [String]) -> ThreadView {
        let json: String = """
            {"revision":1,
             "thread":{"id":"\(thread)","title":"Warm-up","source":"phone","created_at":\(now - 600),"updated_at":\(now),"agent_id":null},
             "summary":null,
             "runs":[\(runs.joined(separator: ","))],
             "older":false,"newest":null,"newest_events":[],"newest_events_cut":false,
             "queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},
             "asks":[],
             "helpers":[{"run_id":"run_wh","parent_run_id":"run_w1","thread_id":"thr_warm_up_helper","agent_id":null,"title":"Read the tests","status":"done","started_at":\(now - 560),"finished_at":\(now - 520),"provider":"claude_code","model":"sonnet","effort":"medium","step":null,"blocking":true,"stop":"/api/runs/run_wh/cancel"}],
             "background":[],"reactions":[],"drafts":[]}
            """
        do {
            return try JSONDecoder().decode(ThreadView.self, from: Data(json.utf8))
        } catch {
            preconditionFailure("the warm-up chat's view does not decode: \(error)")
        }
    }

    private static func record(_ id: String, status: String, start: Double) -> String {
        #"{"id":"\#(id)","thread_id":"\#(thread)","goal":"Measure the build and say what is slow","mode":"task","model":"claude_code:opus","status":"\#(status)","created_at":\#(start),"finished_at":\#(start + 200),"result":"","parent_run_id":null,"source":"phone","effort":"high","input_tokens":1000,"output_tokens":100,"approvals":"auto"}"#
    }

    private static func events(now: Double) -> [EventRecord] {
        var events: [EventRecord] = []
        func add(_ run: String, _ ts: Double, _ kind: String, _ data: [String: JSONValue]) {
            events.append(EventRecord(id: events.count + 1, runId: run, ts: ts, kind: kind, data: data))
        }
        func step(_ run: String, _ at: Double, _ number: Int, tool: String, args: [String: JSONValue], ok: Bool) {
            add(run, at, "model_call", ["purpose": .string("step"), "model": .string("claude_code:opus"), "seconds": .double(2.1), "input_tokens": .int(1000)])
            add(run, at + 1, "assistant", ["step": .int(number), "text": .string(number == 2 ? "Reading the build's settings first." : ""), "thinking": .string("The build is slow in its link step."), "tool_calls": .int(1)])
            add(run, at + 2, "tool_call", ["call_id": .string("\(run)_\(number)"), "tool": .string(tool), "args": .object(args)])
            add(run, at + 3, "tool_result", ["call_id": .string("\(run)_\(number)"), "tool": .string(tool), "ok": .bool(ok), "text": .string("tests/test_build.py::test_link PASSED  [100%]\n1 passed in 0.42 s")])
        }
        for (run, start) in [("run_w1", now - 600), ("run_w2", now - 300)] {
            add(run, start, "run_queued", ["goal": .string("Measure the build and say what is slow"), "mode": .string("task"), "model": .string("claude_code:opus"), "parent_run_id": .null])
            add(run, start + 1, "run_started", [:])
            add(run, start + 2, "first_words", ["text": .string("Looking at the build first."), "model": .string("haiku")])
            step(run, start + 10, 1, tool: "shell", args: ["command": .string("uv run pytest tests/test_build.py -q")], ok: true)
            step(run, start + 20, 2, tool: "read_file", args: ["path": .string("~/Projects/app/build.toml")], ok: true)
            step(run, start + 30, 3, tool: "edit_file", args: ["path": .string("~/Projects/app/build.toml"), "old": .string("jobs = 1"), "new": .string("jobs = 8")], ok: true)
            step(run, start + 40, 4, tool: "write_file", args: ["path": .string("~/Projects/app/notes.md"), "content": .string("The link step takes most of the build.")], ok: false)
        }
        add("run_w1", now - 570, "steer", ["text": .string("Measure the link step alone too.")])
        add("run_w1", now - 560, "tool_call", ["call_id": .string("d1"), "tool": .string("delegate"), "args": .object(["goal": .string("Read the tests")])])
        add("run_w1", now - 559, "tool_result", ["call_id": .string("d1"), "tool": .string("delegate"), "ok": .bool(true), "text": .string("started run_wh")])
        add("run_w1", now - 400, "run_finished", ["status": .string("done"), "result": .string(answer)])
        add("run_w2", now - 100, "run_finished", ["status": .string("failed"), "result": .string("The build failed: the link step timed out after 120 s.")])
        add("run_wh", now - 560, "run_queued", ["goal": .string("Read the tests"), "mode": .string("task"), "parent_run_id": .string("run_w1")])
        add("run_wh", now - 559, "run_started", [:])
        step("run_wh", now - 550, 1, tool: "read_file", args: ["path": .string("~/Projects/app/tests/test_build.py")], ok: true)
        add("run_wh", now - 520, "run_finished", ["status": .string("done"), "result": .string("The tests cover the **link step** alone.")])
        return events
    }

    private static let answer: String = [
        "## Where the build's time goes",
        "The build takes **48 s**; the link step takes `31 s` of it. See [the notes](https://example.com/build).",
        "- Eight jobs cut 9 s\n- The link step waits on the cache\n1. Measure again\n2. Keep the cache",
        "| Step | Time |\n|---|---|\n| compile | 12 s |\n| link | 31 s |",
        "```python\njobs = 8\nbuild(jobs=jobs)\n```",
        "> The slow part was never the compiler.",
    ].joined(separator: "\n\n")
}
