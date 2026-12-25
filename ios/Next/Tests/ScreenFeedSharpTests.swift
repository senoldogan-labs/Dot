import UIKit
import XCTest
import os

@testable import DotEngine
@testable import DotNext

/// Item 4125: a picture zoomed past HD is read in `sharp`, and the change from one stream to the other is not seen.
@MainActor
final class ScreenFeedSharpTests: XCTestCase {
    private var feed: ScreenFeed = ScreenFeed()

    override func setUp() async throws {
        ScreenStandIn.reset()
        feed = ScreenFeed()
        feed.choice = .hd  // whatever link the machine that runs the test has
    }

    override func tearDown() async throws { feed.stop() }

    func testAZoomedPictureIsTakenOverByTheFirstKeyFrameOfSharpAndGoesBackTheSameWay() async throws {
        try await startLive()
        feed.picture.shown(longestSide: 3000)
        try await until("sharp is asked") { ScreenStandIn.asked("sharp") == 1 }
        XCTAssertEqual(feed.quality, .hd)
        XCTAssertEqual(feed.state, .live)
        XCTAssertEqual(ScreenStandIn.ended("hd"), 0, "the running stream goes on until the new one draws")

        ScreenStandIn.send("sharp", Self.key(Self.large, late: 0))
        try await until("sharp draws") { self.feed.quality == .sharp }
        try await until("the old stream ends") { ScreenStandIn.ended("hd") == 1 }
        XCTAssertEqual(feed.state, .live)
        XCTAssertEqual(feed.pictureSize, CGSize(width: 64, height: 48), "the same shape keeps its place")

        feed.picture.shown(longestSide: 1000)
        try await until("HD draws again") { self.feed.quality == .hd }
        try await until("sharp ends") { ScreenStandIn.ended("sharp") == 1 }
        XCTAssertEqual(ScreenStandIn.asked("hd"), 2)
    }

    func testALinkThatFallsBehindInSharpGoesBackToHDAndStaysThere() async throws {
        try await startLive()
        feed.picture.shown(longestSide: 3000)
        try await until("sharp is asked") { ScreenStandIn.asked("sharp") == 1 }
        ScreenStandIn.send("sharp", Self.key(Self.large, late: 0))
        try await until("sharp draws") { self.feed.quality == .sharp }
        for _ in 0..<LagMeter.tooSlowAfter { ScreenStandIn.send("sharp", Self.key(Self.large, late: 5)) }
        try await until("HD draws again") { self.feed.quality == .hd }
        XCTAssertEqual(feed.state, .live)
        try await zoomOutAndInAgain()
        XCTAssertEqual(ScreenStandIn.asked("sharp"), 1)
    }

    func testAMacThatDoesNotKnowSharpLeavesHDAndIsNotAskedAgain() async throws {
        ScreenStandIn.refuse("sharp", status: 422)
        try await startLive()
        feed.picture.shown(longestSide: 3000)
        try await until("sharp is asked") { ScreenStandIn.asked("sharp") == 1 }
        try await zoomOutAndInAgain()
        XCTAssertEqual(ScreenStandIn.asked("sharp"), 1)
        XCTAssertEqual(feed.quality, .hd)
        XCTAssertEqual(feed.state, .live)
        XCTAssertEqual(ScreenStandIn.ended("hd"), 0)
    }

    /// Item 4146: a stream the Mac opened and never sent a picture on is ended, and after a few in a row HD stays.
    func testSharpThatNeverSendsAPictureIsGivenUpAfterAFewTries() async throws {
        feed = ScreenFeed(handover: Handover(within: .milliseconds(150), rest: { _ in .milliseconds(20) }))
        feed.choice = .hd
        try await startLive()
        feed.picture.shown(longestSide: 3000)
        try await until("every try was ended") { ScreenStandIn.ended("sharp") == Handover.mostMisses }
        try await zoomOutAndInAgain()
        XCTAssertEqual(ScreenStandIn.asked("sharp"), Handover.mostMisses)
        XCTAssertEqual(feed.quality, .hd)
        XCTAssertEqual(feed.state, .live)
        XCTAssertEqual(ScreenStandIn.ended("hd"), 0)
    }

    /// While it rests after a miss, a pinch does not open the next stream sooner.
    func testAPinchDoesNotCutTheRestAfterAMissShort() async throws {
        feed = ScreenFeed(handover: Handover(within: .milliseconds(100), rest: { _ in .seconds(60) }))
        feed.choice = .hd
        try await startLive()
        feed.picture.shown(longestSide: 3000)
        try await until("the first try was ended") { ScreenStandIn.ended("sharp") == 1 }
        try await zoomOutAndInAgain()
        XCTAssertEqual(ScreenStandIn.asked("sharp"), 1)
    }

    /// The way back to HD rests after a miss too, however often the late picture says that it is late.
    func testALateSharpPictureDoesNotCutTheRestAfterAMissShort() async throws {
        feed = ScreenFeed(handover: Handover(within: .seconds(10), rest: { _ in .seconds(60) }))
        feed.choice = .hd
        try await startLive()
        feed.picture.shown(longestSide: 3000)
        try await until("sharp is asked") { ScreenStandIn.asked("sharp") == 1 }
        ScreenStandIn.send("sharp", Self.key(Self.large, late: 0))
        try await until("sharp draws") { self.feed.quality == .sharp }
        ScreenStandIn.refuse("hd", status: 422)
        for _ in 0..<LagMeter.tooSlowAfter { ScreenStandIn.send("sharp", Self.key(Self.large, late: 5)) }
        try await until("HD is asked again") { ScreenStandIn.asked("hd") == 2 }
        for _ in 0..<behindAgainAfter * 2 { ScreenStandIn.send("sharp", Self.key(Self.large, late: 5)) }
        try await Task.sleep(for: zoomSettles * 2)
        XCTAssertEqual(ScreenStandIn.asked("hd"), 2)
        XCTAssertEqual(feed.quality, .sharp, "the late picture is still a picture")
    }

    /// A pinch out that settles while the way back to HD rests asks for nothing either.
    func testAPinchThatSettlesDuringTheRestOpensNothing() async throws {
        feed = ScreenFeed(handover: Handover(within: .seconds(10), rest: { _ in .seconds(60) }))
        feed.choice = .hd
        try await startLive()
        feed.picture.shown(longestSide: 3000)
        try await until("sharp is asked") { ScreenStandIn.asked("sharp") == 1 }
        ScreenStandIn.send("sharp", Self.key(Self.large, late: 0))
        try await until("sharp draws") { self.feed.quality == .sharp }
        ScreenStandIn.refuse("hd", status: 422)
        feed.picture.shown(longestSide: 1000)
        for _ in 0..<LagMeter.tooSlowAfter { ScreenStandIn.send("sharp", Self.key(Self.large, late: 5)) }
        try await until("HD is asked again") { ScreenStandIn.asked("hd") == 2 }
        try await Task.sleep(for: zoomSettles * 3)
        XCTAssertEqual(ScreenStandIn.asked("hd"), 2)
    }

    func testAPinchThatPassesByAndLowDataOpenNothing() async throws {
        try await startLive()
        feed.picture.shown(longestSide: 3000)
        feed.picture.shown(longestSide: 1000)
        try await Task.sleep(for: zoomSettles * 2)
        XCTAssertEqual(ScreenStandIn.asked("sharp"), 0)
        feed.choice = .light
        try await until("Low data is live") { self.feed.quality == .light && self.feed.state == .live }
        feed.picture.shown(longestSide: 6000)
        try await Task.sleep(for: zoomSettles * 2)
        XCTAssertEqual(ScreenStandIn.asked("sharp"), 0)
    }

    func testAStreamThatIsOlderOrGivenUpNeverDraws() throws {
        let turn: PictureTurn = PictureTurn()
        XCTAssertFalse(try turn.draw(stream: 1, key: false) {}, "no picture before a key frame")
        XCTAssertTrue(try turn.draw(stream: 1, key: true) {})
        XCTAssertTrue(turn.bar(2))
        XCTAssertFalse(try turn.draw(stream: 2, key: true) {})
        XCTAssertTrue(try turn.draw(stream: 1, key: false) {})
        XCTAssertTrue(try turn.draw(stream: 3, key: true) {})
        XCTAssertFalse(try turn.draw(stream: 1, key: true) {})
        XCTAssertFalse(turn.bar(3), "it has the picture already")
    }

    /// Item 4146: two given up one after the other both stay so, and none draws once the viewer has let go of them.
    func testEveryStreamGivenUpStaysSo() throws {
        let turn: PictureTurn = PictureTurn()
        XCTAssertTrue(try turn.draw(stream: 1, key: true) {})
        XCTAssertTrue(turn.bar(2))
        XCTAssertTrue(turn.bar(3))
        XCTAssertFalse(try turn.draw(stream: 2, key: true) {})
        XCTAssertFalse(try turn.draw(stream: 3, key: true) {})
        XCTAssertTrue(try turn.draw(stream: 4, key: true) {})
        turn.retire(upTo: 5)
        XCTAssertFalse(try turn.draw(stream: 4, key: false) {}, "it had the picture")
        XCTAssertFalse(try turn.draw(stream: 5, key: true) {})
        XCTAssertTrue(try turn.draw(stream: 6, key: true) {})
    }

    /// A first key frame the decoder refuses takes nothing: the stream before it goes on drawing.
    func testAStreamWhoseFirstKeyFrameFailsLeavesThePictureToTheOneBefore() throws {
        let turn: PictureTurn = PictureTurn()
        XCTAssertTrue(try turn.draw(stream: 1, key: true) {})
        XCTAssertThrowsError(
            try turn.draw(stream: 2, key: true) { () throws(VideoFeedError) -> Void in throw VideoFeedError(description: "refused") })
        XCTAssertTrue(try turn.draw(stream: 1, key: false) {})
        XCTAssertTrue(try turn.draw(stream: 2, key: true) {}, "a later key frame of it may still take the picture")
    }

    /// The canvas tells a video picture how large it draws it, and nothing else draws it large.
    func testTheCanvasTellsHowManyPixelsThePictureIsDrawnAt() throws {
        var told: [Double] = []
        let picture: VideoPicture = VideoPicture()
        picture.onShown = { told.append($0) }
        let canvas: LiveCanvas = LiveCanvas(picture: picture)
        canvas.pictureSize = CGSize(width: 1600, height: 1000)
        let window: UIWindow = UIWindow(frame: CGRect(x: 0, y: 0, width: 400, height: 800))
        window.isHidden = false
        canvas.frame = window.bounds
        window.addSubview(canvas)
        canvas.layoutIfNeeded()
        let scale: Double = Double(canvas.traitCollection.displayScale)
        XCTAssertEqual(try XCTUnwrap(told.last), 400 * scale, accuracy: 1)
        canvas.setZoomScale(3, animated: false)
        XCTAssertEqual(try XCTUnwrap(told.last), 1200 * scale, accuracy: 1)
        let player: UIView = UIView(frame: CGRect(x: 0, y: 0, width: 176, height: 110))
        window.addSubview(player)
        player.addSubview(picture)  // as the mini player takes it
        XCTAssertEqual(told.last, 0)
    }

    // MARK: A made-up Mac

    private func startLive() async throws {
        ScreenStandIn.stream("hd", Self.key(Self.small, late: 0))
        ScreenStandIn.stream("light", Self.key(Self.small, late: 0))
        let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ScreenStandIn.self]
        let session: URLSession = URLSession(configuration: configuration)
        let name: String = ScreenStandIn.host
        let host: DaemonHost = DaemonHost(name: name, origin: try XCTUnwrap(URL(string: "https://\(name)")))
        feed.start(api: DaemonAPI(host: host, key: ScreenStandIn.key, session: session, streamSession: session))
        try await until("HD is live") { self.feed.state == .live }
    }

    private func zoomOutAndInAgain() async throws {
        try await Task.sleep(for: zoomSettles * 2)
        feed.picture.shown(longestSide: 1000)
        try await Task.sleep(for: zoomSettles * 2)
        feed.picture.shown(longestSide: 3100)
        try await Task.sleep(for: zoomSettles * 2)
    }

    private func until(_ what: String, _ holds: () -> Bool) async throws {
        for _ in 0..<500 {
            if holds() { return }
            try await Task.sleep(for: .milliseconds(20))
        }
        XCTFail("waited for: \(what)")
        throw CancellationError()
    }

    private struct Picture {
        let avcc: String
        let frame: String
    }

    // A grey key frame of 64 x 48 and of 128 x 96, as VideoToolbox made them.
    private static let small: Picture = Picture(
        avcc: "AWQAC//hAAwnZAALrFaDDeBBhlABAAQo7jyw/fj4AA==",
        frame: "AAAAOgYFMkdWStxcTEM/lO/FETzRQ6gBAAADAAEDAAADAAECAAGGoAsAAAMAAAMAACDaDAOJKAEN/////4AAAABOJbggC//jhRvPf+EdWUXNQwLj/ij62nPlwY3gAF0zuLC6TAvKUeTDMU08QSNEh/otow12aF2lLwplcQIj4AS4slVqhkpl42XIB1CRALIf")
    private static let large: Picture = Picture(
        avcc: "AWQAC//hAAsnZAALrFaDDeCHQAEABCjuPLD9+PgA",
        frame: "AAAAOgYFMkdWStxcTEM/lO/FETzRQ6gBAAADAAEDAAADAAECAAGGoAsAAAMAAAMAACDkDAOJKAEN/////4AAAABPJbggC//jhRvPf+EdWUXNQwLj/ij62nPycNsmyVZEKACXE5aAH0tJOmT7qKNEhfbkrvjVqsLygK5n8oHETo5xgjAHn15wJuyadzxbUCZsBQ==")

    /// A key frame on the wire, captured now or `late` seconds ago.
    private static func key(_ picture: Picture, late: Double) -> Data {
        guard let avcc: Data = Data(base64Encoded: picture.avcc), let frame: Data = Data(base64Encoded: picture.frame) else { return Data() }
        var payload: Data = Data()
        withUnsafeBytes(of: UInt16(avcc.count).bigEndian) { payload.append(contentsOf: $0) }
        payload.append(avcc)
        payload.append(frame)
        var message: Data = Data([1])
        withUnsafeBytes(of: UInt32(payload.count).bigEndian) { message.append(contentsOf: $0) }
        let micros: UInt64 = UInt64((ProcessInfo.processInfo.systemUptime + 100 - late) * 1_000_000)
        withUnsafeBytes(of: micros.bigEndian) { message.append(contentsOf: $0) }
        message.append(payload)
        return message
    }
}

/// A Mac whose screen streams stay open: what each quality sends, which were asked, and which the phone ended.
private final class ScreenStandIn: URLProtocol, @unchecked Sendable {
    static let key: String = "phone.0123456789ab." + String(repeating: "A", count: 43)

    private struct State {
        // Cancellation of a prior test's URL session can finish after this state was reset.
        let host: String = "screen-\(UUID().uuidString.lowercased()).ts.net"
        var first: [String: Data] = [:]
        var refused: [String: Int] = [:]
        var asked: [String: Int] = [:]
        var ended: [String: Int] = [:]
        var open: [String: ScreenStandIn] = [:]
    }

    private static let state: OSAllocatedUnfairLock<State> = OSAllocatedUnfairLock(initialState: State())
    private var loop: CFRunLoop?
    private var quality: String?

    static var host: String { state.withLock { $0.host } }
    static func reset() { state.withLock { $0 = State() } }
    static func stream(_ quality: String, _ first: Data) { state.withLock { $0.first[quality] = first } }
    static func refuse(_ quality: String, status: Int) { state.withLock { $0.refused[quality] = status } }
    static func asked(_ quality: String) -> Int { state.withLock { $0.asked[quality] ?? 0 } }
    static func ended(_ quality: String) -> Int { state.withLock { $0.ended[quality] ?? 0 } }

    /// `data` on the newest stream of `quality`, on the thread its loading runs on.
    static func send(_ quality: String, _ data: Data) {
        guard let stream: ScreenStandIn = state.withLock({ $0.open[quality] }), let loop = stream.loop else { return }
        CFRunLoopPerformBlock(loop, CFRunLoopMode.commonModes.rawValue) { stream.client?.urlProtocol(stream, didLoad: data) }
        CFRunLoopWakeUp(loop)
    }

    override class func canInit(with request: URLRequest) -> Bool {
        guard let host = request.url?.host else { return false }
        return host.hasPrefix("screen-") && host.hasSuffix(".ts.net")
    }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let url: URL = request.url else { return }
        let items: [URLQueryItem] = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        if url.path == "/api/proof" {
            let nonce: String = items.first { $0.name == "nonce" }?.value ?? ""
            answer(url, status: 200)
            client?.urlProtocol(self, didLoad: Data(#"{"proof":"\#(expectedProof(key: Self.key, nonce: nonce))"}"#.utf8))
            client?.urlProtocolDidFinishLoading(self)
            return
        }
        let quality: String = items.first { $0.name == "quality" }?.value ?? ""
        self.quality = quality
        loop = CFRunLoopGetCurrent()
        let fixture: (Int?, Data?)? = Self.state.withLock { state in
            guard url.host == state.host else { return nil }
            state.asked[quality, default: 0] += 1
            state.open[quality] = self
            return (state.refused[quality], state.first[quality])
        }
        guard let (refused, first) = fixture else {
            client?.urlProtocol(self, didFailWithError: URLError(.cancelled))
            return
        }
        answer(url, status: refused ?? 200)
        if refused != nil {
            client?.urlProtocol(self, didLoad: Data(#"{"message":"unknown quality","context":{}}"#.utf8))
            client?.urlProtocolDidFinishLoading(self)
        } else if let first {
            client?.urlProtocol(self, didLoad: first)
        }
    }

    private func answer(_ url: URL, status: Int) {
        guard let response: HTTPURLResponse = HTTPURLResponse(
            url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/octet-stream"])
        else { return }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
    }

    override func stopLoading() {
        guard let quality else { return }
        Self.state.withLock {
            guard request.url?.host == $0.host else { return }
            $0.ended[quality, default: 0] += 1
        }
    }
}
