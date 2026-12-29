import Foundation
import XCTest

@testable import DotEngine

/// Watching from the phone (items 1837-1839): the live stream's frames, the cast's frames, the input the page takes, and
/// the rules of what a run drives, its hold, its action now, smoothness and quality.
final class LiveVideoTests: XCTestCase {
    /// A frame as `dotagent/desktop/live.py`'s `avc_message` writes it.
    private func message(_ kind: UInt8, micros: UInt64, config: Data, frame: Data) -> Data {
        var payload: Data = Data()
        if kind == 1 {
            payload.append(contentsOf: [UInt8(config.count >> 8), UInt8(config.count & 0xFF)])
            payload.append(config)
        }
        payload.append(frame)
        var out: Data = Data([kind])
        out.append(contentsOf: withUnsafeBytes(of: UInt32(payload.count).bigEndian, Array.init))
        out.append(contentsOf: withUnsafeBytes(of: micros.bigEndian, Array.init))
        out.append(payload)
        return out
    }

    /// An `avcC` record with one SPS and one PPS and 4-byte lengths.
    private let avcc: Data = Data([1, 0x64, 0, 0x32, 0xFF, 0xE1, 0, 3, 0x67, 0x64, 0x32, 1, 0, 2, 0x68, 0xEE])

    private var stream: Data {
        message(1, micros: 1_500_000, config: avcc, frame: Data([0, 0, 0, 1, 0x65]))
            + message(2, micros: 1_516_666, config: Data(), frame: Data([0, 0, 0, 1, 0x41]))
    }

    func testTheFramesAreReadWhateverTheChunksAre() throws {
        let bytes: Data = stream
        let whole: [LiveFrame] = try splitLiveFrames(bytes).frames
        XCTAssertEqual(whole.map(\.kind), [.key, .delta])
        XCTAssertEqual(whole.map(\.micros), [1_500_000, 1_516_666])
        for cut in 0...bytes.count {
            var rest: Data = Data()
            var frames: [LiveFrame] = []
            for chunk in [bytes.prefix(cut), bytes.suffix(from: cut)] {
                let split = try splitLiveFrames(rest + chunk)
                frames += split.frames
                rest = split.rest
            }
            XCTAssertEqual(frames, whole, "cut at \(cut)")
            XCTAssertTrue(rest.isEmpty)
        }
    }

    func testAKeyFrameCarriesTheDecodersConfiguration() throws {
        let key: LiveFrame = try XCTUnwrap(try splitLiveFrames(stream).frames.first)
        let split = try XCTUnwrap(splitKeyPayload(key.payload))
        XCTAssertEqual(split.avcc, avcc)
        XCTAssertEqual(split.frame, Data([0, 0, 0, 1, 0x65]))
        let configuration: AVCConfiguration = try XCTUnwrap(avcConfiguration(split.avcc))
        XCTAssertEqual(configuration.sequenceSets, [Data([0x67, 0x64, 0x32])])
        XCTAssertEqual(configuration.pictureSets, [Data([0x68, 0xEE])])
        XCTAssertEqual(configuration.nalLengthSize, 4)
        XCTAssertNil(avcConfiguration(avcc.prefix(9)), "a record cut short is no configuration")
    }

    func testABlackNoticeIsReadWithItsReasonAndIsNotAPicture() throws {
        let notice: LiveFrame = try XCTUnwrap(try splitLiveFrames(message(3, micros: 0, config: Data(), frame: Data("display_asleep".utf8))).frames.first)
        XCTAssertEqual(notice.kind, .notice)
        XCTAssertEqual(blackReason(of: notice), .displayAsleep)
        XCTAssertEqual(blackReason(of: LiveFrame(kind: .notice, micros: 0, payload: Data("clear".utf8))), .clear)
        XCTAssertNil(blackReason(of: LiveFrame(kind: .notice, micros: 0, payload: Data("later".utf8))), "an unknown reason is no reason")
        XCTAssertNil(blackReason(of: LiveFrame(kind: .delta, micros: 0, payload: Data("locked".utf8))))
    }

    func testABlackNoticeDoesNotOutliveItsStream() {
        // A notice, then the link breaks; the screen came back meanwhile: the new stream sends frames, no `clear`.
        let told: BlackNotice = BlackNotice(reason: nil).hearing(.locked)
        XCTAssertEqual(told.reason, .locked)
        XCTAssertFalse(told.framesAreFresh, "black frames are not a fresh picture")
        let reconnected: BlackNotice = told.streamEnded()
        XCTAssertNil(reconnected.reason, "no stale locked/asleep words over the picture of the new stream")
        XCTAssertTrue(reconnected.framesAreFresh, "the new stream's frames make the picture fresh again")
        // Still black: the daemon tells the new viewer at once, and a clear ends it.
        XCTAssertEqual(reconnected.hearing(.displayAsleep).reason, .displayAsleep)
        XCTAssertNil(told.hearing(.clear).reason)
    }

    func testAStreamThatIsNotTheDaemonsEnds() {
        var broken: Data = stream
        broken[0] = 9
        XCTAssertThrowsError(try splitLiveFrames(broken))
    }
}

final class WatchRulesTests: XCTestCase {
    private func call(_ id: Int, _ tool: String, _ args: [String: JSONValue], call: String) -> EventRecord {
        EventRecord(id: id, runId: "run_1", ts: Double(id), kind: "tool_call", data: ["tool": .string(tool), "args": .object(args), "call_id": .string(call)])
    }

    private func result(_ id: Int, call: String) -> EventRecord {
        EventRecord(id: id, runId: "run_1", ts: Double(id), kind: "tool_result", data: ["call_id": .string(call)])
    }

    private func event(_ id: Int, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
        EventRecord(id: id, runId: "run_1", ts: Double(id), kind: kind, data: data)
    }

    private func helper(_ run: String, status: String, started: Double, tool: String?) -> HelperView {
        HelperView(
            runId: run, parentRunId: "run_1", threadId: "thr_\(run)", agentId: nil, title: "Helper \(run)", status: status,
            startedAt: started, finishedAt: nil, provider: "x", model: "m", effort: nil,
            step: tool.map { HelperStep(tool: $0, target: "", line: "", at: started) }, blocking: false, stop: "")
    }

    /// Item 2288: the chat's own run first, then the helpers at work on a surface, newest first; a helper's surface from
    /// its own events when the chat holds them, else from the step it is at.
    func testTheLiveRunsAreTheChatsOwnThenItsHelpersAtWork() {
        let own: RunRecord = RunRecord(
            id: "run_1", threadId: "thr_1", goal: "g", mode: "task", model: "m", status: "running", createdAt: 1, finishedAt: nil,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        let helpers: [HelperView] = [
            helper("run_a", status: "running", started: 10, tool: "browser_act"),
            helper("run_b", status: "running", started: 20, tool: "shell"),
            helper("run_c", status: "done", started: 30, tool: "browser_act"),
            helper("run_d", status: "running", started: 40, tool: nil),
        ]
        let events: [String: [EventRecord]] = ["run_d": [call(5, "desktop_act", [:], call: "d")]]
        let found: [LiveCandidate] = liveCandidates(
            own: own, ownEvents: [call(1, "browser_open", [:], call: "a")], helpers: helpers, events: { events[$0] ?? [] })
        XCTAssertEqual(found.map(\.run), ["run_1", "run_d", "run_a"])
        XCTAssertEqual(found.map(\.surface), [.browser, .desktop, .browser])
        XCTAssertEqual(found.map(\.helper), [nil, "Helper run_d", "Helper run_a"])
        // A chat whose own run drives nothing still shows its helpers.
        let helpersOnly: [LiveCandidate] = liveCandidates(
            own: own, ownEvents: [call(1, "shell", [:], call: "a")], helpers: helpers, events: { events[$0] ?? [] })
        XCTAssertEqual(helpersOnly.map(\.run), ["run_d", "run_a"])
    }

    func testTheMiniPlayerNeedsAFreshFrameAndAnActiveSurface() {
        let desktop = call(1, "desktop_act", [:], call: "a")
        let working = liveAction([desktop])
        let finished = liveAction([desktop, result(2, call: "a"), call(3, "shell", [:], call: "b")])
        XCTAssertTrue(showsLiveMiniPlayer(surface: .desktop, active: true, freshFrame: true, action: working))
        XCTAssertFalse(showsLiveMiniPlayer(surface: .desktop, active: true, freshFrame: true, action: finished))
        XCTAssertFalse(showsLiveMiniPlayer(surface: .desktop, active: true, freshFrame: false, action: working))
        XCTAssertFalse(showsLiveMiniPlayer(surface: .browser, active: true, freshFrame: false, action: nil))
        XCTAssertTrue(showsLiveMiniPlayer(surface: .browser, active: true, freshFrame: true, action: nil))
        XCTAssertFalse(showsLiveMiniPlayer(surface: .browser, active: false, freshFrame: true, action: nil))
    }

    func testTheSurfaceIsTheNewestStepsOwn() {
        XCTAssertNil(runSurface([call(1, "shell", [:], call: "a")]))
        XCTAssertEqual(runSurface([call(1, "browser_act", [:], call: "a"), call(2, "shell", [:], call: "b")]), .browser)
        XCTAssertEqual(runSurface([call(1, "browser_act", [:], call: "a"), call(2, "desktop_act", [:], call: "b")]), .desktop)
        // web_fetch is the web, not a browser the phone can show.
        XCTAssertNil(runSurface([call(1, "web_fetch", [:], call: "a")]))
    }

    func testTheHoldIsTheNewestTakeoverOrHandback() {
        XCTAssertEqual(runHold([]), .free)
        XCTAssertEqual(runHold([event(1, "takeover", ["by": .string("screen")])]), .held(onScreen: true))
        XCTAssertEqual(runHold([event(1, "takeover", ["source": .string("ui")])]), .held(onScreen: false))
        XCTAssertEqual(runHold([event(1, "takeover", ["by": .string("screen")]), event(2, "handback", [:])]), .free)
    }

    func testTheActionIsTheNewestUnansweredStepOfThePage() {
        let steps: JSONValue = .array([
            .object(["action": .string("fill"), "ref": .string("e5"), "text": .string("Ada\nLovelace")]),
            .object(["action": .string("click"), "ref": .string("e9")]),
        ])
        let acting: [EventRecord] = [call(1, "browser_act", ["steps": steps], call: "a")]
        XCTAssertEqual(liveAction(acting)?.call.tool, "browser_act")
        XCTAssertNil(liveAction(acting + [result(2, call: "a")]), "between steps there is no action")
        XCTAssertNil(liveAction(acting + [event(2, "run_finished", [:])]))
        let opening: [EventRecord] = [call(1, "browser_new_tab", ["url": .string("https://example.com")], call: "b")]
        XCTAssertEqual(liveAction(opening).map { [$0.call.tool, $0.call.target] }, ["browser_new_tab", "https://example.com"])
        // The tool a real run opened its page with (claude_code:haiku, 2026-11-25).
        let opened: [EventRecord] = [call(1, "browser_open", ["url": .string("http://127.0.0.1:49905/")], call: "e")]
        XCTAssertEqual(liveAction(opened)?.call.target, "http://127.0.0.1:49905/")
        let desktop: [EventRecord] = [call(1, "desktop_act", ["steps": .array([.object(["action": .string("key"), "key": .string("cmd+s")])])], call: "c")]
        XCTAssertEqual(liveAction(desktop)?.call.tool, "desktop_act")
        XCTAssertNil(liveAction([call(1, "shell", ["command": .string("ls")], call: "d")]))
    }

    func testACastMessageCarriesTheTabsAddressAndPicture() {
        let jpeg: Data = Data([0xFF, 0xD8, 0xFF, 0xD9])
        let message: SSEMessage = SSEMessage(
            event: "frame", data: "{\"url\": \"https://example.com/\", \"jpeg_b64\": \"\(jpeg.base64EncodedString())\"}", id: nil)
        XCTAssertEqual(castFrame(of: message), CastFrame(url: "https://example.com/", jpeg: jpeg))
        XCTAssertNil(castFrame(of: SSEMessage(event: "opening", data: "{}", id: nil)))
    }

    /// Item 4203: a closed last tab is no page, while a page that stands still (keep-alives only) stays as it is.
    func testTheCastTellsNoPageApartFromAPageThatStandsStill() {
        func frame(_ address: String) -> SSEMessage {
            SSEMessage(event: "frame", data: "{\"url\": \"\(address)\", \"jpeg_b64\": \"/9j/2Q==\"}", id: nil)
        }
        let idle: SSEMessage = SSEMessage(event: "cast_idle", data: "{}", id: nil)
        let first: CastNews = .frame(CastFrame(url: "https://a.example/", jpeg: Data([0xFF, 0xD8, 0xFF, 0xD9])))
        let second: CastNews = .frame(CastFrame(url: "https://b.example/", jpeg: Data([0xFF, 0xD8, 0xFF, 0xD9])))
        XCTAssertEqual(castNews(of: [frame("https://a.example/")]), first)
        XCTAssertEqual(castNews(of: []), .unchanged)
        XCTAssertEqual(castNews(of: [idle]), .noPage)
        XCTAssertEqual(castNews(of: [frame("https://a.example/"), idle]), .noPage)
        XCTAssertEqual(castNews(of: [idle, frame("https://b.example/")]), second)
    }

    /// Item 4418: the pointer comes beside the pictures, in its order, as shares of the page; one off the page is no way.
    func testTheCastTellsWhereThePointerGoes() {
        func told(_ x: Double, _ y: Double, _ click: Bool) -> SSEMessage {
            SSEMessage(event: "pointer", data: "{\"x\": \(x), \"y\": \(y), \"width\": 1280, \"height\": 800, \"click\": \(click)}", id: nil)
        }
        let picture: SSEMessage = SSEMessage(event: "frame", data: "{\"url\": \"https://a.example/\", \"jpeg_b64\": \"/9j/2Q==\"}", id: nil)
        let gone: SSEMessage = SSEMessage(event: "pointer_gone", data: "{}", id: nil)
        let messages: [SSEMessage] = [told(640, 200, false), picture, told(640, 200, true), told(1500, 200, false), gone]
        XCTAssertEqual(
            castPointers(of: messages),
            [.goes(CastPointer(x: 0.5, y: 0.25, click: false)), .goes(CastPointer(x: 0.5, y: 0.25, click: true)), .gone])
        XCTAssertEqual(castNews(of: [picture, told(1, 1, false)]), castNews(of: [picture]), "a pointer after a picture does not hide it")
    }

    func testTheMeterCountsTheLastTwoSeconds() {
        var meter: LiveFrameMeter = LiveFrameMeter(opened: 10)
        XCTAssertNil(meter.firstFrameMs)
        for frame in 0..<90 { meter = meter.seeing(at: 10.4 + Double(frame) / 30) }
        XCTAssertEqual(meter.firstFrameMs, 400)
        XCTAssertEqual(meter.fps(at: 10.4 + 89.0 / 30), 30, accuracy: 0.6)
        XCTAssertEqual(meter.fps(at: 20), 0)
        XCTAssertEqual(meter.frames, 90)
    }

    func testAPictureThatFallsBehindMakesTheLinkTooSlow() {
        var lag: LagMeter = LagMeter()
        // On time: arrival keeps pace with capture.
        for frame in 0..<30 { lag = lag.seeing(micros: UInt64(frame) * 33_333, arrival: 100 + Double(frame) / 30) }
        XCTAssertFalse(lag.tooSlow)
        // Then each frame comes 1.5 s later than its capture would have it.
        for frame in 30..<41 { lag = lag.seeing(micros: UInt64(frame) * 33_333, arrival: 101.5 + Double(frame) / 30) }
        XCTAssertFalse(lag.tooSlow, "eleven late frames are not yet a slow link")
        lag = lag.seeing(micros: 41 * 33_333, arrival: 101.5 + 41.0 / 30)
        XCTAssertTrue(lag.tooSlow)
        lag = lag.seeing(micros: 42 * 33_333, arrival: 100 + 42.0 / 30)
        XCTAssertFalse(lag.tooSlow, "one on time resets the count")
    }

    func testAutoReadsLightOnACostlyLinkOrAfterFallingBehind() {
        XCTAssertEqual(watchQuality(choice: .auto, costlyLink: false, fellBehindInHD: false), .hd)
        XCTAssertEqual(watchQuality(choice: .auto, costlyLink: true, fellBehindInHD: false), .light)
        XCTAssertEqual(watchQuality(choice: .auto, costlyLink: false, fellBehindInHD: true), .light)
        XCTAssertEqual(watchQuality(choice: .hd, costlyLink: true, fellBehindInHD: true), .hd)
        XCTAssertEqual(watchQuality(choice: .light, costlyLink: false, fellBehindInHD: false), .light)
    }

    /// Item 4125: the Mac's own pixels are read once the picture is drawn at more than HD has, and only instead of HD.
    func testAZoomedPictureReadsSharpInPlaceOfHDAlone() {
        func read(_ base: WatchQuality, _ reading: WatchQuality, _ shown: Double) -> WatchQuality {
            zoomedQuality(base: base, reading: reading, shown: shown, sharpOut: false)
        }
        // A phone held upright, fitted and zoomed: 402 points at 3x, then 2x and 5x.
        XCTAssertEqual(read(.hd, .hd, 1206), .hd)
        XCTAssertEqual(read(.hd, .hd, 2412), .sharp)
        XCTAssertEqual(read(.hd, .sharp, 6030), .sharp)
        // On its side and not zoomed it counts alike: 677 points at 3x stay HD, a large iPad's 1366 at 2x do not.
        XCTAssertEqual(read(.hd, .hd, 2031), .hd)
        XCTAssertEqual(read(.hd, .hd, 2732), .sharp)
        // Back and forth at the edges: between HD's pixels and 1.15 of them, what is read stays.
        XCTAssertEqual(read(.hd, .hd, 2208), .hd)
        XCTAssertEqual(read(.hd, .hd, 2209), .sharp)
        XCTAssertEqual(read(.hd, .sharp, 2000), .sharp)
        XCTAssertEqual(read(.hd, .sharp, 1920), .sharp)
        XCTAssertEqual(read(.hd, .sharp, 1919), .hd)
        XCTAssertEqual(read(.hd, .hd, 2000), .hd)
        XCTAssertEqual(read(.hd, .sharp, 0), .hd)  // no canvas draws it: the mini player
        // Low data, the choice's or Auto's on a weak link, never reads more.
        XCTAssertEqual(read(.light, .light, 6030), .light)
        XCTAssertEqual(read(.light, .sharp, 6030), .light)
        // A link that fell behind in sharp, or a Mac that does not know it, stays in HD.
        XCTAssertEqual(zoomedQuality(base: .hd, reading: .sharp, shown: 6030, sharpOut: true), .hd)
    }
}

final class RemoteInputTests: XCTestCase {
    private func json(_ events: [RemoteInputEvent]) throws -> [[String: JSONValue]] {
        let data: Data = try JSONEncoder().encode(RemoteInputBatch(events: events))
        let batch: [String: JSONValue] = try JSONDecoder().decode([String: JSONValue].self, from: data)
        return try XCTUnwrap(batch["events"]?.array).compactMap(\.object)
    }

    func testEventsAreWrittenAsTheDaemonTakesThem() throws {
        let place: PictureFraction = PictureFraction(x: 0.25, y: 0.5)
        let written: [[String: JSONValue]] = try json(
            tapEvents(at: place, button: .left, clicks: 1, modifiers: []) + [.wheel(place, dx: 0, dy: 120), .key("Enter"), .text("hi")])
        XCTAssertEqual(written.map { $0["kind"]?.string }, ["move", "down", "up", "wheel", "key", "text"])
        XCTAssertEqual(written[1], ["kind": .string("down"), "x": .double(0.25), "y": .double(0.5), "button": .string("left"), "clicks": .int(1)])
        XCTAssertEqual(written[3]["dy"]?.double, 120)
        XCTAssertEqual(written[4]["key"]?.string, "Enter")
        XCTAssertEqual(written[5]["text"]?.string, "hi")
    }

    func testLongTextAndManyEventsAreCutToTheDaemonsLimits() {
        let text: String = String(repeating: "a", count: 1200)
        let events: [RemoteInputEvent] = textEvents(text)
        XCTAssertEqual(events.count, 3)
        XCTAssertEqual(events.last, .text(String(repeating: "a", count: 200)))
        XCTAssertEqual(inputBatches(Array(repeating: .key("a"), count: 130)).map(\.count), [64, 64, 2])
    }

    func testADragUpScrollsThePageDownOnItsOwnScale() {
        let scroll = scrollFor(dx: 0, dy: -100, drawnWidth: 390, pageWidth: 1280)
        XCTAssertEqual(scroll.dy, 328.2, accuracy: 0.1)
        XCTAssertEqual(scroll.dx, 0)
        XCTAssertEqual(scrollFor(dx: 0, dy: -100_000, drawnWidth: 390, pageWidth: 1280).dy, 4000)
    }
}

/// The calls against a stand-in daemon: the quality asked, the chunks read, a refusal's words, the input's answer.
final class WatchAPITests: XCTestCase {
    override func setUp() {
        super.setUp()
        WatchStandIn.reset()
    }

    private func api() -> DaemonAPI {
        let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [WatchStandIn.self]
        let session: URLSession = URLSession(configuration: configuration)
        return DaemonAPI(host: DaemonHost(name: "watch.ts.net", origin: URL(string: "https://watch.ts.net")!), key: "k", session: session, streamSession: session)
    }

    func testTheScreenIsReadInTheQualityAskedAndInChunks() async throws {
        WatchStandIn.answer = (200, Data([1, 2, 3, 4, 5]))
        var read: Data = Data()
        for try await chunk in api().screenLive(quality: .light) { read.append(chunk) }
        XCTAssertEqual(read, Data([1, 2, 3, 4, 5]))
        XCTAssertEqual(WatchStandIn.seen.first, "GET /api/screen/live?quality=light&notices=1")
    }

    func testARefusedStreamSaysTheDaemonsWords() async {
        WatchStandIn.answer = (403, Data(#"{"message": "macOS has not granted Screen Recording to the app that runs Dot"}"#.utf8))
        do {
            for try await _ in api().screenLive(quality: .hd) {}
            XCTFail("a refused stream ends with its refusal")
        } catch let error as DaemonRequestError {
            XCTAssertEqual(error.statusCode, 403)
            XCTAssertEqual(error.detail, "macOS has not granted Screen Recording to the app that runs Dot")
        } catch {
            XCTFail("unexpected \(error)")
        }
    }

    /// Item 3799: the daemon's refusal for a missing grant is not tried again; its capture that failed to start is.
    func testAScreenRefusedForNoGrantIsNotReadAgain() async {
        let refusal: Data = Data(#"{"message": "macOS has not granted Screen Recording to the app that runs Dot", "context": {"reason": "permission"}}"#.utf8)
        for (code, body, refused, retried) in [(403, refusal, true, false), (500, Data(#"{"message": "ScreenCaptureKit failed", "context": {}}"#.utf8), false, true)] {
            WatchStandIn.answer = (code, body)
            do {
                for try await _ in api().screenLive(quality: .hd) {}
                XCTFail("a refused stream ends with its refusal")
            } catch let error as DaemonRequestError {
                XCTAssertEqual(error.refusedForScreenRecording, refused)
                XCTAssertEqual(error.isRetryable, retried)
            } catch {
                XCTFail("unexpected \(error)")
            }
        }
    }

    func testInputIsPostedAndThePagesSizeRead() async throws {
        WatchStandIn.answer = (200, Data(#"{"accepted": 3, "url": "https://example.com/", "width": 1280, "height": 720}"#.utf8))
        let taken: RemoteInputResult = try await api().sendInput(run: "run_1", events: tapEvents(at: PictureFraction(x: 0.5, y: 0.5), button: .left, clicks: 1, modifiers: []))
        // A Mac from before item 4175 does not say that it takes corrections.
        XCTAssertEqual(taken, RemoteInputResult(accepted: 3, url: "https://example.com/", width: 1280, height: 720, corrects: nil, leftOut: nil))
        XCTAssertEqual(WatchStandIn.seen, ["POST /api/runs/run_1/input"])
        WatchStandIn.answer = (200, Data(#"{"accepted": 1, "url": "https://example.com/", "width": 1280, "height": 720, "corrects": true}"#.utf8))
        let newer: RemoteInputResult = try await api().sendInput(run: "run_1", events: [.correct(erased: 1, text: "a")])
        XCTAssertEqual(newer.corrects, true)
        WatchStandIn.answer = (200, Data(#"{"accepted": 1, "url": "https://example.com/", "width": 1280, "height": 720, "corrects": true, "left_out": true}"#.utf8))
        let slow: RemoteInputResult = try await api().sendInput(run: "run_1", events: [.go(.back)])
        XCTAssertEqual(slow.leftOut, true)
    }

    func testATakeoverTheDaemonRefusesSaysWhy() async {
        WatchStandIn.answer = (409, Data(#"{"message": "using the page from the screen is switched off: [browser] remote_input, in Settings › Access › Browser"}"#.utf8))
        do {
            try await api().takeOverOnScreen(run: "run_1")
            XCTFail("refused")
        } catch {
            XCTAssertEqual(error.statusCode, 409)
            XCTAssertTrue(error.detail.hasPrefix("using the page from the screen is switched off"))
        }
        XCTAssertEqual(WatchStandIn.seen, ["POST /api/runs/run_1/takeover/screen"])
    }

    /// Item 2754: the X on a wait at work ends the run's wait, by the run's own path; a run that waits on no condition
    /// answers 409 with its words.
    func testEndingAWaitPostsToTheRunsWait() async throws {
        WatchStandIn.answer = (202, Data("{}".utf8))
        try await api().endWait(run: "run_1")
        XCTAssertEqual(WatchStandIn.seen, ["POST /api/runs/run_1/wait/end"])
        WatchStandIn.answer = (409, Data(#"{"message": "the run is not waiting on a condition"}"#.utf8))
        do {
            try await api().endWait(run: "run_1")
            XCTFail("refused")
        } catch {
            XCTAssertEqual(error.statusCode, 409)
            XCTAssertEqual(error.detail, "the run is not waiting on a condition")
        }
    }
}

/// Answers every request with one status and body, and keeps what was asked.
final class WatchStandIn: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var answer: (Int, Data) = (200, Data())
    nonisolated(unsafe) static var seen: [String] = []
    private static let lock: NSLock = NSLock()

    static func reset() {
        lock.withLock {
            answer = (200, Data())
            seen = []
        }
    }

    override class func canInit(with request: URLRequest) -> Bool { request.url?.host == "watch.ts.net" }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let url: URL = request.url else { return }
        // The proof gate's ask (item 2957), answered and not counted among the watch requests.
        if url.path == "/api/proof" {
            let nonce: String = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "nonce" }?.value ?? ""
            client?.urlProtocol(self, didReceive: HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data("{\"proof\":\"\(expectedProof(key: "k", nonce: nonce))\"}".utf8))
            client?.urlProtocolDidFinishLoading(self)
            return
        }
        let (status, body): (Int, Data) = Self.lock.withLock {
            Self.seen.append("\(request.httpMethod ?? "GET") \(url.path)\(url.query.map { "?\($0)" } ?? "")")
            return Self.answer
        }
        let response: HTTPURLResponse = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: body)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
