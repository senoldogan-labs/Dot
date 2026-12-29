import AVFoundation
import DotEngine
import Foundation
import Network
import Observation
import UIKit
import os

// The two live pictures (items 1838-1839): the Mac's screen (H.264, `ScreenFeed`) and a run's browser tab (JPEG frames,
// `CastFeed`). Each reads on a task of its own, off the main thread; the main thread hears the picture's size, the first
// frame and the frame rate at most twice a second, so the chat under a mini player never stutters. The views stop their
// feeds when the app leaves the screen. A chat's browser feed listens while the preview is hidden to show new frames.

/// What stands in place of the picture, or that it is live.
enum FeedState: Equatable, Sendable {
    case idle
    case connecting
    case live
    /// The run's browser has no page: its last tab closed, and a new one sends pictures on the same stream (item 4203).
    case noPage
    /// The link broke or the Mac's capture failed; it is tried again by itself.
    case reconnecting(reason: String)
    /// The daemon refused (no Screen Recording, a run that is not active): tried again only on Retry.
    case stopped(reason: String)
    /// The run ended: its browser has no page left to cast.
    case ended
}

/// A frame keeps the chat preview visible for five seconds. Keep-alives do not renew it.
@MainActor
@Observable
final class LiveFrameFreshness {
    private(set) var isFresh: Bool = false
    @ObservationIgnored private var deadline: ContinuousClock.Instant?
    @ObservationIgnored private var expiry: Task<Void, Never>?

    isolated deinit { expiry?.cancel() }

    func arrived() {
        deadline = ContinuousClock.now.advanced(by: .seconds(5))
        isFresh = true
        guard expiry == nil else { return }
        expiry = Task { [weak self] in
            while let deadline = self?.deadline {
                do {
                    try await ContinuousClock().sleep(until: deadline)
                } catch {
                    return
                }
                if self?.deadline == deadline {
                    self?.reset()
                    return
                }
            }
        }
    }

    func reset() {
        expiry?.cancel()
        expiry = nil
        deadline = nil
        isFresh = false
    }
}

/// What the reading task tells the main thread.
private enum FeedReport: Sendable {
    case size(CGSize)
    case meter(firstFrameMs: Int?, fps: Double)
    case behind
    /// The picture is black and why, or it came back (`clear`) (item 3779).
    case notice(BlackReason)
}

/// How long the feed waits before the next try: 1, 2, 4, then 8 s.
func feedRetryDelay(attempt: Int) -> Duration { .seconds(min(8, 1 << min(max(attempt - 1, 0), 3))) }

/// The words of a failed read: the daemon's own, else what went wrong on the way.
func feedReason(_ error: any Error) -> String {
    if let failure = error as? DaemonRequestError {
        if let words: String = proofWords(failure) { return words }
        // No Screen Recording on the Mac: the words the black notice says of it.
        if failure.refusedForScreenRecording { return blackWords(.permission) }
        if !failure.detail.isEmpty { return failure.detail }
        // The daemon's 5xx with no words of its own: on the screen, its capture did not start (a busy or sleeping Mac).
        if let code = failure.statusCode, code >= 500 {
            return String(localized: "The Mac's screen capture did not start; trying again.", comment: "Live picture: the daemon failed to start the capture (5xx)")
        }
        if case .transport(_, let underlying) = failure { return underlying.localizedDescription }
        return failure.description
    }
    if let failure = error as? VideoFeedError { return failure.description }
    return error.localizedDescription
}

/// Whether a failed read is worth trying again by itself: the link, the daemon's 5xx (the Mac's capture failed as it
/// started), a stream that broke; not a refusal (4xx).
func feedRetries(_ error: any Error) -> Bool {
    guard let failure = error as? DaemonRequestError else { return true }
    return failure.isRetryable
}

/// Debug builds: the meter's numbers, for the PR's measurements (`Library/Caches/dotnext-watch.txt`).
enum WatchProbe {
    static func note(_ line: String) {
        #if DEBUG
            guard let folder: URL = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first else { return }
            let file: URL = folder.appending(path: "dotnext-watch.txt")
            let stamped: Data = Data("\(Date.now.timeIntervalSince1970) \(line)\n".utf8)
            if let handle = try? FileHandle(forWritingTo: file) {
                handle.seekToEndOfFile()
                handle.write(stamped)
                try? handle.close()
            } else {
                try? stamped.write(to: file)
            }
        #endif
    }
}

/// A picture that stays behind says so again after this many more late frames.
let behindAgainAfter: Int = 60

/// The patience with a stream opened to take the picture over (item 4146).
struct Handover: Sendable {
    /// How long it may stay without a picture.
    let within: Duration
    /// The rest after the given number of streams in a row that never drew, before another is opened.
    let rest: @Sendable (Int) -> Duration
    /// After this many in a row `sharp` is not asked again while the viewer is open.
    static let mostMisses: Int = 4
    static let usual: Handover = Handover(within: .seconds(10), rest: { feedRetryDelay(attempt: $0) })
}

// MARK: The Mac's screen

/// The Mac's screen, live (`GET /api/screen/live`), drawn on `picture` by the phone's own H.264 decoder. A picture drawn
/// larger than HD has is read in `sharp` without a break (item 4125): the new stream takes the picture over with its
/// first key frame, and only then is the old one ended.
@MainActor
@Observable
final class ScreenFeed {
    let freshness: LiveFrameFreshness = LiveFrameFreshness()
    private(set) var state: FeedState = .idle {
        didSet {
            if state != .live { freshness.reset() }
        }
    }
    private(set) var pictureSize: CGSize = CGSize(width: 1920, height: 1248)
    private(set) var fps: Double = 0
    private(set) var firstFrameMs: Int?
    /// Why the picture is black, while it is (item 3779): the view says this instead of "Live" over black.
    private(set) var black: BlackNotice = BlackNotice(reason: nil)
    var blackReason: BlackReason? { black.reason }
    /// The quality read now: that of the stream that draws.
    private(set) var quality: WatchQuality = .hd
    /// The owner's choice (Settings of the viewer); Auto lets the link decide.
    var choice: WatchQualityChoice = .auto {
        didSet {
            guard choice != oldValue else { return }
            fellBehind = false
            if api != nil { restart() }
        }
    }
    @ObservationIgnored let picture: VideoPicture = VideoPicture()
    @ObservationIgnored private var api: DaemonAPI?
    /// The stream that draws, and one opened to take the picture over from it: never more than these two.
    @ObservationIgnored private var drawing: Reading?
    @ObservationIgnored private var coming: Reading?
    /// The quality the picture's size asks for, until it has asked long enough.
    @ObservationIgnored private var settling: (quality: WatchQuality, task: Task<Void, Never>)?
    @ObservationIgnored private var opened: Int = 0
    @ObservationIgnored private let turn: PictureTurn = PictureTurn()
    @ObservationIgnored private var shownLongestSide: Double = 0
    @ObservationIgnored private var fellBehind: Bool = false
    /// The link fell behind in `sharp`, the Mac does not know it or never sent a picture of it: HD stays while this viewer
    /// is open.
    @ObservationIgnored private var sharpOut: Bool = false
    @ObservationIgnored private let handover: Handover
    /// The streams in a row that were opened to take the picture over and never drew, and the rest after the last.
    @ObservationIgnored private var misses: Int = 0
    @ObservationIgnored private var resting: Task<Void, Never>?
    @ObservationIgnored private var costly: Bool = false
    @ObservationIgnored private let path: NWPathMonitor = NWPathMonitor()
    @ObservationIgnored private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "watch")

    /// One stream being read, by the number it draws under.
    private struct Reading {
        let number: Int
        let quality: WatchQuality
        let task: Task<Void, Never>
    }

    convenience init() { self.init(handover: .usual) }

    init(handover: Handover) {
        self.handover = handover
        picture.onShown = { [weak self] longestSide in
            self?.shownLongestSide = longestSide
            self?.reconsider()
        }
        path.pathUpdateHandler = { [weak self] update in
            let costly: Bool = update.isExpensive || update.isConstrained
            Task { @MainActor [weak self] in self?.linkChanged(costly: costly) }
        }
        path.start(queue: DispatchQueue(label: "dev.dotagent.phone.next.watch.path"))
    }

    isolated deinit {
        path.cancel()
        endStreams()
    }

    var running: Bool { drawing != nil }

    /// What the choice and the link give, before the picture's size has its say.
    private var base: WatchQuality { watchQuality(choice: choice, costlyLink: costly, fellBehindInHD: fellBehind) }

    /// Starts reading (or again, after a stop or a refusal).
    func start(api: DaemonAPI) {
        self.api = api
        // Each opening tries HD again under Auto: the link that fell behind last time may be a better one now.
        fellBehind = false
        restart()
    }

    #if DEBUG
        /// A still picture in place of a Mac's, for the screenshot harness.
        func showSample(_ image: UIImage) {
            pictureSize = image.size
            let view: UIImageView = UIImageView(image: image)
            view.frame = picture.bounds
            view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            picture.addSubview(view)
            state = .live
        }
    #endif

    /// Stops reading: the Mac stops its capture a moment after its last viewer goes.
    func stop() {
        endStreams()
        state = .idle
        fps = 0
        black = BlackNotice(reason: nil)
    }

    private func endStreams() {
        drawing?.task.cancel()
        coming?.task.cancel()
        settling?.task.cancel()
        resting?.cancel()
        drawing = nil
        coming = nil
        settling = nil
        resting = nil
        // Their tasks end when they next look: a frame on its way draws nothing any more.
        turn.retire(upTo: opened)
    }

    private func linkChanged(costly: Bool) {
        guard costly != self.costly else { return }
        self.costly = costly
        if api != nil, choice == .auto, running { restart() }
    }

    private func restart() {
        guard let api else { return }
        endStreams()
        misses = 0
        quality = base
        firstFrameMs = nil
        fps = 0
        black = BlackNotice(reason: nil)
        state = .connecting
        drawing = open(api: api, quality: quality)
    }

    /// Reads a stream of `quality`, again after it breaks while it is the one that draws.
    private func open(api: DaemonAPI, quality: WatchQuality) -> Reading {
        opened += 1
        let number: Int = opened
        let turn: PictureTurn = turn
        let feeder: H264Feeder = H264Feeder(renderer: picture.displayLayer.sampleBufferRenderer)
        let report: @Sendable (FeedReport) async -> Void = { [weak self] report in
            await self?.heard(report, from: number)
        }
        let task: Task<Void, Never> = Task { [weak self] in
            var attempt: Int = 0
            while !Task.isCancelled {
                let began: Double = ProcessInfo.processInfo.systemUptime
                do {
                    try await Self.pump(api: api, quality: quality, stream: number, turn: turn, feeder: feeder, opened: began, report: report)
                    if Task.isCancelled || self?.letGo(number, error: nil) == true { return }
                    // The Mac stopped sending (its capture failed, or it slept): tried again.
                    attempt += 1
                    self?.state = .reconnecting(reason: String(localized: "The Mac stopped sending its screen.", comment: "Watch: the live screen's stream ended (web watch.ended)"))
                } catch is CancellationError {
                    return
                } catch {
                    if Task.isCancelled || self?.letGo(number, error: error) == true { return }
                    guard feedRetries(error) else {
                        self?.state = .stopped(reason: feedReason(error))
                        self?.endStreams()
                        return
                    }
                    attempt += 1
                    self?.state = .reconnecting(reason: feedReason(error))
                }
                // The next stream says again whether the picture is black; a stale reason would stand over a live one.
                if let self { self.black = self.black.streamEnded() }
                self?.logger.warning("screen feed broke attempt=\(attempt, privacy: .public)")
                do {
                    try await Task.sleep(for: feedRetryDelay(attempt: attempt))
                } catch {
                    return
                }
                // Reconnecting, with why, stays until a frame comes.
            }
        }
        return Reading(number: number, quality: quality, task: task)
    }

    /// A stream that ended or failed before it took the picture over is let go without a word: the one that draws goes on,
    /// and what the picture's size asks for is looked at again after a rest.
    private func letGo(_ number: Int, error: (any Error)?) -> Bool {
        guard let coming, coming.number == number else { return false }
        self.coming = nil
        // A Mac from before `sharp` refuses the word: it is not asked again.
        if coming.quality == .sharp, (error as? DaemonRequestError)?.statusCode == 422 { sharpOut = true }
        missed(coming, why: error.map { String(describing: $0) } ?? "ended")
        return true
    }

    /// A stream never took the picture over: the next one waits, longer each time, and `sharp` is given up for this viewer
    /// after a few, as each try is a capture of its own on the Mac (item 4146).
    private func missed(_ reading: Reading, why: String) {
        misses += 1
        if reading.quality == .sharp, misses >= Handover.mostMisses { sharpOut = true }
        logger.warning(
            "screen feed not taken over quality=\(reading.quality.rawValue, privacy: .public) misses=\(self.misses, privacy: .public) why=\(why, privacy: .public)")
        // A pinch that settles during the rest asks for nothing: the rest's end looks again.
        settling?.task.cancel()
        settling = nil
        let rest: Duration = handover.rest(misses)
        resting?.cancel()
        resting = Task { [weak self] in
            do {
                try await Task.sleep(for: rest)
            } catch {
                return
            }
            self?.resting = nil
            self?.reconsider()
        }
    }

    /// The stream on its way has the picture: the one before it is ended.
    private func takeOver() {
        guard let next = coming else { return }
        drawing?.task.cancel()
        drawing = next
        coming = nil
        misses = 0
        quality = next.quality
        WatchProbe.note("screen took_over quality=\(next.quality.rawValue)")
        reconsider()
    }

    /// Ends the stream on its way, unless its first key frame is on the picture already: then it draws.
    private func dropComing() {
        guard let next = coming else { return }
        guard turn.bar(next.number) else { return takeOver() }
        next.task.cancel()
        coming = nil
    }

    /// Notes the quality the picture's drawn size asks for; it is followed once it has been asked for `zoomSettles` long.
    private func reconsider() {
        let reading: WatchQuality = coming?.quality ?? quality
        let wanted: WatchQuality = zoomedQuality(base: base, reading: reading, shown: shownLongestSide, sharpOut: sharpOut)
        guard state == .live, black.reason == nil, resting == nil, wanted != reading else {
            settling?.task.cancel()
            settling = nil
            return
        }
        guard settling?.quality != wanted else { return }
        settling?.task.cancel()
        let task: Task<Void, Never> = Task { [weak self] in
            do {
                try await Task.sleep(for: zoomSettles)
            } catch {
                return
            }
            self?.settling = nil
            self?.follow(wanted)
        }
        settling = (wanted, task)
    }

    /// Goes to `wanted` without a break: the picture stays until the new stream's first key frame is there.
    private func follow(_ wanted: WatchQuality) {
        guard coming?.quality != wanted else { return }
        dropComing()
        guard wanted != quality, let api else { return }
        let reading: Reading = open(api: api, quality: wanted)
        coming = reading
        let within: Duration = handover.within
        Task { [weak self] in
            do {
                try await Task.sleep(for: within)
            } catch {
                return
            }
            self?.giveUp(reading)
        }
    }

    /// The Mac took the request and sent no picture in time: the stream that draws stays, and only its capture runs on.
    private func giveUp(_ reading: Reading) {
        guard coming?.number == reading.number else { return }
        dropComing()
        // It drew at the last moment: `dropComing` let it take the picture over.
        guard drawing?.number != reading.number else { return }
        missed(reading, why: "no picture in time")
    }

    private func heard(_ report: FeedReport, from number: Int) {
        guard !Task.isCancelled else { return }
        if number == coming?.number {
            // Only a frame it drew says a size: with its first key frame the picture is its own.
            guard case .size(let size) = report else { return }
            takeOver()
            // The same screen in more or fewer pixels keeps the shape it is laid out in, so zoom and place stay.
            if abs(size.width / size.height - pictureSize.width / pictureSize.height) > 0.01 { pictureSize = size }
            return
        }
        guard number == drawing?.number else { return }
        switch report {
        case .size(let size):
            pictureSize = size
        case .meter(let first, let rate):
            if black.framesAreFresh { freshness.arrived() }  // black frames arrive, but are not a fresh picture (3779)
            if state != .live {
                state = .live
                reconsider()
            }
            if firstFrameMs == nil, let first {
                firstFrameMs = first
                WatchProbe.note("screen quality=\(quality.rawValue) first_frame_ms=\(first)")
            }
            fps = rate
            WatchProbe.note("screen quality=\(quality.rawValue) fps=\(String(format: "%.1f", rate))")
        case .notice(let reason):
            black = black.hearing(reason)
            if !black.framesAreFresh {
                freshness.reset()
                dropComing()
            }
            reconsider()
        case .behind:
            linkFellBehind()
        }
    }

    private func linkFellBehind() {
        if quality == .sharp {
            // Back to HD first, and there while this viewer is open.
            sharpOut = true
            WatchProbe.note("screen fell_behind quality=sharp")
            // It says so again and again; a try that just failed rests first, and the rest's end looks again.
            if resting == nil { follow(base) }
        } else if coming?.quality == .sharp {
            // Opening `sharp` is what the link cannot take: HD stays.
            sharpOut = true
            dropComing()
        } else if quality == .hd, choice == .auto, !fellBehind {
            // HD fell behind the link: Auto goes on in the light quality.
            fellBehind = true
            WatchProbe.note("screen fell_behind quality=hd")
            restart()
        }
    }

    /// Reads the stream until it ends, drawing each frame once the picture is its own; tells the main thread what it
    /// needs, at most twice a second.
    private nonisolated static func pump(
        api: DaemonAPI, quality: WatchQuality, stream: Int, turn: PictureTurn, feeder: H264Feeder, opened: Double,
        report: @escaping @Sendable (FeedReport) async -> Void
    ) async throws {
        var rest: Data = Data()
        var meter: LiveFrameMeter = LiveFrameMeter(opened: opened)
        var lag: LagMeter = LagMeter()
        var told: Double = 0
        for try await chunk in api.screenLive(quality: quality) {
            let split = try splitLiveFrames(rest.isEmpty ? chunk : rest + chunk)
            rest = split.rest
            for frame in split.frames {
                // A reader that was replaced draws nothing more: another owns the picture.
                try Task.checkCancellation()
                if frame.kind == .notice {  // not a picture: never the decoder or the meter (item 3779)
                    if let reason: BlackReason = DotEngine.blackReason(of: frame) { await report(.notice(reason)) }
                    continue
                }
                var size: CGSize?
                let drew: Bool = try turn.draw(stream: stream, key: frame.kind == .key) { () throws(VideoFeedError) -> Void in
                    size = try feeder.feed(frame)
                }
                guard drew else { continue }
                if let size { await report(.size(size)) }
                let now: Double = ProcessInfo.processInfo.systemUptime
                meter = meter.seeing(at: now)
                lag = lag.seeing(micros: frame.micros, arrival: now)
                // Said again while it lasts: what was done about it the first time may not have been enough.
                if lag.lateInARow % behindAgainAfter == LagMeter.tooSlowAfter { await report(.behind) }
                if meter.frames == 1 || now - told >= 0.5 {
                    told = now
                    await report(.meter(firstFrameMs: meter.firstFrameMs, fps: meter.fps(at: now)))
                }
            }
        }
    }
}

// MARK: A run's browser

/// A run's browser tab as Chrome paints it (`GET /api/runs/{id}/screencast`), the newest frame on `picture`, with Dot's
/// pointer over it.
@MainActor
@Observable
final class CastFeed {
    let run: String
    let freshness: LiveFrameFreshness = LiveFrameFreshness()
    private(set) var state: FeedState = .idle {
        didSet {
            if state != .live { freshness.reset() }
        }
    }
    private(set) var pictureSize: CGSize = CGSize(width: 1280, height: 800)
    private(set) var address: String = ""
    private(set) var fps: Double = 0
    private(set) var firstFrameMs: Int?
    @ObservationIgnored let picture: CastPicture = CastPicture()
    @ObservationIgnored private var task: Task<Void, Never>?

    init(run: String) {
        self.run = run
    }

    isolated deinit { task?.cancel() }

    var running: Bool { task != nil }

    func start(api: DaemonAPI) {
        task?.cancel()
        firstFrameMs = nil
        state = .connecting
        let run: String = run
        let show: @Sendable (Shown) async -> Void = { [weak self] frame in
            await self?.show(frame)
        }
        let point: @Sendable (CastPointerNews) async -> Void = { [weak self] news in
            await self?.point(news)
        }
        let idle: @Sendable () async -> Void = { [weak self] in
            await self?.showNoPage()
        }
        task = Task { [weak self] in
            var attempt: Int = 0
            while !Task.isCancelled {
                let opened: Double = ProcessInfo.processInfo.systemUptime
                do {
                    try await Self.pump(api: api, run: run, opened: opened, show: show, point: point, idle: idle)
                    if Task.isCancelled { return }
                    // The cast ends with the run.
                    self?.state = .ended
                    self?.task = nil
                    return
                } catch is CancellationError {
                    return
                } catch {
                    if Task.isCancelled { return }
                    guard feedRetries(error) else {
                        self?.state = .stopped(reason: feedReason(error))
                        self?.task = nil
                        return
                    }
                    attempt += 1
                    self?.state = .reconnecting(reason: feedReason(error))
                }
                do {
                    try await Task.sleep(for: feedRetryDelay(attempt: attempt))
                } catch {
                    return
                }
                // Reconnecting, with why, stays until a frame comes.
            }
        }
    }

    func stop() {
        task?.cancel()
        task = nil
        if state != .ended { state = .idle }
        fps = 0
    }

    #if DEBUG
        /// A still picture of a page at `address`, for the screenshot harness, with Dot's pointer pressing at `pointer`.
        func showSample(_ image: UIImage, address: String, pointer: CastPointer?) {
            picture.image = image
            if let pointer { picture.point(pointer) }
            pictureSize = image.size
            self.address = address
            state = .live
        }
    #endif

    /// A decoded frame, with the meter's numbers. `@unchecked` only because `UIImage` is not `Sendable`: the image
    /// is decoded once here and never mutated, and `show` consumes it on the main actor.
    struct Shown: @unchecked Sendable {
        let image: UIImage
        let address: String
        let firstFrameMs: Int?
        let fps: Double
    }

    private func showNoPage() {
        guard !Task.isCancelled, task != nil else { return }
        fps = 0
        state = .noPage
        picture.hidePointer()
    }

    private func point(_ news: CastPointerNews) {
        guard !Task.isCancelled, task != nil else { return }
        switch news {
        case .goes(let pointer): picture.point(pointer)
        case .gone: picture.hidePointer()
        }
    }

    private func show(_ frame: Shown) {
        guard !Task.isCancelled, task != nil else { return }
        picture.image = frame.image
        if frame.image.size != pictureSize { pictureSize = frame.image.size }
        if address != frame.address { address = frame.address }
        freshness.arrived()
        if state != .live { state = .live }
        if firstFrameMs == nil, let first = frame.firstFrameMs {
            firstFrameMs = first
            WatchProbe.note("cast first_frame_ms=\(first)")
        }
        if abs(fps - frame.fps) >= 0.5 { fps = frame.fps }
    }

    /// Reads the cast until it ends; decodes only the newest frame of what came at once, so a slow phone shows the page
    /// as it is now.
    private nonisolated static func pump(
        api: DaemonAPI, run: String, opened: Double, show: @escaping @Sendable (Shown) async -> Void,
        point: @escaping @Sendable (CastPointerNews) async -> Void, idle: @escaping @Sendable () async -> Void
    ) async throws {
        var parser: SSEParser = SSEParser()
        var meter: LiveFrameMeter = LiveFrameMeter(opened: opened)
        var noted: Double = 0
        for try await chunk in api.screencast(run: run) {
            let messages: [SSEMessage] = parser.feed(chunk)
            // Before the picture, which takes a moment to decode: the pointer is told ahead of what it does.
            for news in castPointers(of: messages) { await point(news) }
            let frame: CastFrame
            switch castNews(of: messages) {
            case .frame(let newest): frame = newest
            case .noPage:
                await idle()
                continue
            case .unchanged: continue
            }
            guard let image: UIImage = await UIImage(data: frame.jpeg)?.byPreparingForDisplay() else { continue }
            let now: Double = ProcessInfo.processInfo.systemUptime
            meter = meter.seeing(at: now)
            let fps: Double = meter.fps(at: now)
            if now - noted >= 2 {
                noted = now
                WatchProbe.note("cast fps=\(String(format: "%.1f", fps))")
            }
            await show(Shown(image: image, address: frame.url, firstFrameMs: meter.firstFrameMs, fps: fps))
        }
    }
}
