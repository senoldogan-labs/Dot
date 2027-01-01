import DotEngine
import Foundation
import MetricKit
import UIKit
import os

/// The app's own performance record for the owner (item 1926): what iOS's MetricKit measures of the app (a day's CPU time,
/// hangs, launch, memory, disk writes, network, and the counts of its crash and hang reports) and the app's own counters
/// of each time it was open (`appReport`), how long its messages waited for their answers (`timings`, item 3890) and how long it
/// took to start from nothing (`launch`, item 4482). The reports wait in a file of the app's caches and go to the owner's Mac
/// (`POST /api/phone/metrics`) when the app is open and paired: nothing is sent while it is in the background, and
/// nothing goes anywhere else. A report not sent stays for the next time (the newest `limit` are kept).
@MainActor
final class PerfReporter: NSObject, MXMetricManagerSubscriber {
    nonisolated static let limit: Int = 200
    private nonisolated let shelf: PerfReportShelf
    private var recording: Task<Void, Never>?
    private var opened: PerfReading?
    private var openedWall: Double = 0
    private var sending: Bool = false
    private var inForeground: Bool = false
    private var started: Bool = false
    /// The messages that wait for their answer on screen and the times of those that are done (item 3890).
    var timings: SendTimings = SendTimings()
    /// The start from nothing (item 4482), from the app's coming to the screen for the first time until it leaves it.
    private var launch: LaunchTiming?
    private var called: Double?
    /// What the start opens, where that is known before the app comes to the screen.
    private var launchPlace: LaunchTiming.Place?
    /// What of the launch was drawn and waits to be given to the screen, and the link that tells of it: iOS calls one only while
    /// someone holds it.
    private var drawn: [(inout LaunchTiming, Double) -> Void] = []
    private var link: UIUpdateLink?
    private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "perf")

    init(file: URL? = nil) {
        shelf = PerfReportShelf(file: file)
        super.init()
    }

    /// Starts hearing MetricKit's deliveries (iOS hands them about once a day, and the diagnostics as they come).
    func start() {
        guard !started else { return }
        started = true
        MXMetricManager.shared.add(self)
    }

    // MARK: The start from nothing (item 4482)

    /// iOS called the app at `time`: its first coming to the screen says whether the owner's tap started it.
    func called(at time: Double) {
        called = time
        NotificationCenter.default.addObserver(self, selector: #selector(comesToTheScreen), name: UIScene.willEnterForegroundNotification, object: nil)
    }

    @objc private func comesToTheScreen() {
        guard let called else { return }
        self.called = nil
        guard let age: Double = processAge() else { return }
        let now: Double = ProcessInfo.processInfo.systemUptime
        launch = LaunchTiming(
            process: now - age, called: called, shown: now, saysPrepared: ProcessInfo.processInfo.environment["ActivePrewarm"] == "1")
        if let launchPlace { launch?.opens(launchPlace) }
    }

    /// The app's first picture is being drawn.
    func drawsFrame() { onceOnScreen { $0.drewFrame(at: $1) } }

    /// The start opens `place` by itself, or (`nil`) what a tap named, whose rows wait for the Mac.
    func launchOpens(_ place: LaunchTiming.Place?) {
        launchPlace = place
        launch?.opens(place)
    }

    /// The first rows of `place` are being drawn.
    func drawsRows(of place: LaunchTiming.Place) {
        if launch?.waits(for: place) == true { onceOnScreen { $0.drewRows(of: place, at: $1) } }
    }

    /// Tells the launch under way when what is being drawn now was given to the screen.
    private func onceOnScreen(_ tell: @escaping (inout LaunchTiming, Double) -> Void) {
        guard launch != nil else { return }
        drawn.append(tell)
        guard drawn.count == 1 else { return }
        // Two signs come after the picture's commit, and the first of them counts: a link, told right after a commit but of the
        // app's very first one only with the next, and a task, which waits for its turn.
        Task { givenToTheScreen() }
        guard let scene: UIWindowScene = UIApplication.shared.connectedScenes.lazy.compactMap({ $0 as? UIWindowScene }).first else { return }
        let link: UIUpdateLink = UIUpdateLink(windowScene: scene)
        link.addAction(to: .afterCATransactionCommit) { [weak self] _, _ in self?.givenToTheScreen() }
        link.isEnabled = true
        self.link = link
    }

    private func givenToTheScreen() {
        link?.isEnabled = false
        link = nil
        let now: Double = ProcessInfo.processInfo.systemUptime
        if var launch {
            for tell in drawn { tell(&launch, now) }
            self.launch = launch
        }
        drawn = []
    }

    /// The app came to the screen: a time open starts.
    func appeared() {
        inForeground = true
        opened = PerfCounters.shared.reading()
        openedWall = Date().timeIntervalSince1970
    }

    /// The app left the screen: the time it was open becomes a report, sent the next time it opens.
    func disappeared() {
        inForeground = false
        let started: LaunchTiming? = launch
        launch = nil
        guard let from: PerfReading = opened, let to: PerfReading = PerfCounters.shared.reading() else { return }
        opened = nil
        var reports: [PhoneReport] = [
            appReport(from: from, to: to, openedAt: openedWall, appVersion: Self.appVersion, osVersion: Self.osVersion)
        ]
        // What still waits for its answer will not be seen: left out, and told with the rest.
        timings = timings.leftAll()
        if !timings.isEmpty {
            reports.append(timingReport(
                timings, openedAt: openedWall, endedAt: Date().timeIntervalSince1970, appVersion: Self.appVersion, osVersion: Self.osVersion))
            timings = timings.told()
        }
        if let report: PhoneReport = started?.report(now: to.at, wall: to.wall, appVersion: Self.appVersion, osVersion: Self.osVersion) {
            reports.append(report)
        }
        let previous: Task<Void, Never>? = recording
        recording = Task { [shelf, reports] in
            await previous?.value
            await shelf.add(reports)
        }
    }

    /// Sends the reports held, oldest first, `PhoneReports.most` at a time; those that could not go wait for the next.
    func send(with api: DaemonAPI) async {
        guard inForeground, !sending else { return }
        sending = true
        defer { sending = false }
        await recording?.value
        while inForeground, !Task.isCancelled {
            let batch: [PhoneReport] = await shelf.batch()
            guard inForeground, !Task.isCancelled, !batch.isEmpty else { return }
            do {
                try await api.sendMetrics(batch)
            } catch {
                logger.warning(
                    "performance reports not sent count=\(batch.count, privacy: .public) error=\(error.description, privacy: .public)")
                // Refused for good (a 422): dropped, or it would block every newer report. Anything else is kept for the next
                // time the app opens: the record is the owner's, not worth a retry loop now.
                guard error.refusesTheReportsForGood else { return }
            }
            await shelf.remove(batch)
        }
    }

    static var appVersion: String {
        let short: String = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
        let build: String = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"
        return "\(short) (\(build))"
    }

    static var osVersion: String { "iOS \(UIDevice.current.systemVersion)" }

    // MARK: MetricKit

    nonisolated func didReceive(_ payloads: [MXMetricPayload]) {
        let reports: [PhoneReport] = payloads.map(metricReport)
        Task { [shelf] in await shelf.add(reports) }
    }

    nonisolated func didReceive(_ payloads: [MXDiagnosticPayload]) {
        let reports: [PhoneReport] = payloads.flatMap { [diagnosticReport($0)] + hangReports($0) }
        Task { [shelf] in await shelf.add(reports) }
    }
}

/// One serialized owner of the file: a report added during a send is not lost when the sent batch is removed.
actor PerfReportShelf {
    private let overrideFile: URL?
    private var held: [PhoneReport]?
    private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "perf")

    init(file: URL?) { overrideFile = file }

    private var file: URL { overrideFile ?? URL.cachesDirectory.appending(path: "dotnext-perf-reports.json") }

    private func reports() -> [PhoneReport] {
        if let held { return held }
        let read: [PhoneReport] = Self.load(file)
        held = read
        return read
    }

    func batch() -> [PhoneReport] { reportsToSend(reports()).send }

    func add(_ incoming: [PhoneReport]) {
        save(heldReports(reports(), adding: incoming, limit: PerfReporter.limit))
    }

    func remove(_ batch: [PhoneReport]) {
        save(reports().filter { !batch.contains($0) })
    }

    private func save(_ reports: [PhoneReport]) {
        held = reports
        do {
            try JSONEncoder().encode(reports).write(to: file, options: .atomic)
        } catch {
            logger.error("performance reports not kept path=\(self.file.path, privacy: .public) error=\(String(describing: error), privacy: .public)")
        }
    }

    private static func load(_ file: URL) -> [PhoneReport] {
        guard let data: Data = try? Data(contentsOf: file) else { return [] }
        do {
            return try JSONDecoder().decode([PhoneReport].self, from: data)
        } catch {
            Logger(subsystem: "dev.dotagent.phone.next", category: "perf").warning(
                "held performance reports unreadable, started again error=\(String(describing: error), privacy: .public)")
            return []
        }
    }
}

/// The report of one time the app was open, from the readings at its start and end. Pure.
func appReport(from: PerfReading, to: PerfReading, openedAt: Double, appVersion: String, osVersion: String) -> PhoneReport {
    let seconds: Double = max(0, to.at - from.at)
    let traffic: TrafficCounts = to.traffic.since(from.traffic)
    var report: PhoneReport = PhoneReport(source: .app, beginsAt: openedAt, endsAt: openedAt + seconds, appVersion: appVersion, osVersion: osVersion)
    report.openS = seconds
    report.cpuS = Double(to.usage.cpuNanoseconds &- from.usage.cpuNanoseconds) / 1_000_000_000
    report.bytesIn = traffic.bytesIn
    report.bytesOut = traffic.bytesOut
    report.requests = traffic.requests
    report.streamOpens = traffic.streamOpens
    report.streamBreaks = traffic.streamBreaks
    report.redraws = to.publishes - from.publishes
    return report
}

/// The report of the messages' times of one time the app was open, the newest `PhoneReport.mostTimes`. Pure.
func timingReport(_ timings: SendTimings, openedAt: Double, endedAt: Double, appVersion: String, osVersion: String) -> PhoneReport {
    var report: PhoneReport = PhoneReport(source: .app, beginsAt: openedAt, endsAt: max(openedAt, endedAt), appVersion: appVersion, osVersion: osVersion)
    report.answerMs = Array(timings.answerMs.suffix(PhoneReport.mostTimes))
    report.earlyLineMs = Array(timings.earlyLineMs.suffix(PhoneReport.mostTimes))
    report.untimedMessages = timings.untimed
    return report
}

/// One bucket of a MetricKit histogram, in seconds.
struct HistogramBucket: Equatable, Sendable {
    let start: Double
    let end: Double
    let count: Int
}

/// The time a histogram holds in all, each bucket's count at its middle. Pure.
func histogramTotal(_ buckets: [HistogramBucket]) -> Double {
    buckets.reduce(0) { $0 + Double($1.count) * ($1.start + $1.end) / 2 }
}

/// The middle of the bucket the histogram's median falls in; `nil` for an empty one. Pure.
func histogramMedian(_ buckets: [HistogramBucket]) -> Double? {
    let total: Int = buckets.reduce(0) { $0 + $1.count }
    guard total > 0 else { return nil }
    var seen: Int = 0
    for bucket in buckets.sorted(by: { $0.start < $1.start }) {
        seen += bucket.count
        if seen * 2 >= total { return (bucket.start + bucket.end) / 2 }
    }
    return nil
}

private func buckets(_ histogram: MXHistogram<UnitDuration>) -> [HistogramBucket] {
    var read: [HistogramBucket] = []
    for case let bucket as MXHistogramBucket<UnitDuration> in histogram.bucketEnumerator {
        read.append(
            HistogramBucket(
                start: bucket.bucketStart.converted(to: .seconds).value, end: bucket.bucketEnd.converted(to: .seconds).value, count: bucket.bucketCount))
    }
    return read
}

private func mebibytes(_ value: Measurement<UnitInformationStorage>) -> Double { value.converted(to: .mebibytes).value }

/// A day of MetricKit's measures as a report: numbers only.
private func metricReport(_ payload: MXMetricPayload) -> PhoneReport {
    var report: PhoneReport = PhoneReport(
        source: .metrickit, beginsAt: payload.timeStampBegin.timeIntervalSince1970, endsAt: payload.timeStampEnd.timeIntervalSince1970,
        appVersion: payload.latestApplicationVersion, osVersion: payload.metaData?.osVersion ?? "")
    report.foregroundS = payload.applicationTimeMetrics?.cumulativeForegroundTime.converted(to: .seconds).value
    report.backgroundS = payload.applicationTimeMetrics?.cumulativeBackgroundTime.converted(to: .seconds).value
    report.cpuS = payload.cpuMetrics?.cumulativeCPUTime.converted(to: .seconds).value
    report.gpuS = payload.gpuMetrics?.cumulativeGPUTime.converted(to: .seconds).value
    report.hangS = payload.applicationResponsivenessMetrics.map { histogramTotal(buckets($0.histogrammedApplicationHangTime)) }
    // iOS counts the launches whose process it had started before the tap apart from the others.
    report.launchMs = payload.applicationLaunchMetrics.flatMap {
        histogramMedian(buckets($0.histogrammedTimeToFirstDraw) + buckets($0.histogrammedOptimizedTimeToFirstDraw))
    }.map { $0 * 1000 }
    report.peakMemoryMb = payload.memoryMetrics.map { mebibytes($0.peakMemoryUsage) }
    report.diskWritesMb = payload.diskIOMetrics.map { mebibytes($0.cumulativeLogicalWrites) }
    if let network: MXNetworkTransferMetric = payload.networkTransferMetrics {
        report.cellularMb = mebibytes(network.cumulativeCellularDownload) + mebibytes(network.cumulativeCellularUpload)
        report.wifiMb = mebibytes(network.cumulativeWifiDownload) + mebibytes(network.cumulativeWifiUpload)
    }
    report.scrollHitchMsPerS = payload.animationMetrics?.scrollHitchTimeRatio.value
    return report
}

/// The ten longest hangs of a delivery, each as a report of its own (item 4486): how long it was and where in the code it stood, as
/// numbers that only the build's own symbols turn into names.
private func hangReports(_ payload: MXDiagnosticPayload) -> [PhoneReport] {
    (payload.hangDiagnostics ?? []).sorted { $0.hangDuration > $1.hangDuration }.prefix(10).map { hang in
        let stacks: Data = hang.callStackTree.jsonRepresentation()
        var report: PhoneReport = PhoneReport(
            source: .metrickit, beginsAt: payload.timeStampBegin.timeIntervalSince1970, endsAt: payload.timeStampEnd.timeIntervalSince1970,
            appVersion: hang.metaData.applicationBuildVersion, osVersion: hang.metaData.osVersion)
        report.hangMs = Int(hang.hangDuration.converted(to: .milliseconds).value)
        let places: [HangPlace] = hangPlaces(in: stacks, app: ProcessInfo.processInfo.processName)
        if places.isEmpty {
            Logger(subsystem: "dev.dotagent.phone.next", category: "perf")
                .warning("a hang's call stacks could not be read bytes=\(stacks.count, privacy: .public)")
        }
        report.hangPlaces = places
        return report
    }
}

/// A delivery of MetricKit's diagnostics as a report: how many of each, never their contents.
private func diagnosticReport(_ payload: MXDiagnosticPayload) -> PhoneReport {
    var report: PhoneReport = PhoneReport(
        source: .metrickit, beginsAt: payload.timeStampBegin.timeIntervalSince1970, endsAt: payload.timeStampEnd.timeIntervalSince1970,
        appVersion: payload.crashDiagnostics?.first?.metaData.applicationBuildVersion ?? payload.hangDiagnostics?.first?.metaData.applicationBuildVersion ?? "",
        osVersion: payload.crashDiagnostics?.first?.metaData.osVersion ?? payload.hangDiagnostics?.first?.metaData.osVersion ?? "")
    report.crashes = payload.crashDiagnostics?.count ?? 0
    report.hangReports = payload.hangDiagnostics?.count ?? 0
    report.cpuExceptions = payload.cpuExceptionDiagnostics?.count ?? 0
    report.diskWriteExceptions = payload.diskWriteExceptionDiagnostics?.count ?? 0
    return report
}
