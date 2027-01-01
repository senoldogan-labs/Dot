import Foundation

// The phone's own performance record (item 1926): `POST /api/phone/metrics` and its summary, `GET /api/phone/metrics`.

/// One report of the phone's: `metrickit` (a day of iOS's measures, or the counts of a diagnostics delivery) or `app`
/// (one time the app was open, its own counters). A measure a report does not carry is `nil`, and left out of the JSON.
public struct PhoneReport: Codable, Sendable, Equatable {
    public enum Source: String, Codable, Sendable {
        case metrickit
        case app
    }

    public let source: Source
    public let beginsAt: Double
    public let endsAt: Double
    public let appVersion: String
    public let osVersion: String
    public var foregroundS: Double?
    public var backgroundS: Double?
    public var cpuS: Double?
    public var gpuS: Double?
    public var hangS: Double?
    public var launchMs: Double?
    public var peakMemoryMb: Double?
    public var diskWritesMb: Double?
    public var cellularMb: Double?
    public var wifiMb: Double?
    public var scrollHitchMsPerS: Double?
    public var crashes: Int?
    public var hangReports: Int?
    public var cpuExceptions: Int?
    public var diskWriteExceptions: Int?
    public var openS: Double?
    public var bytesIn: Int?
    public var bytesOut: Int?
    public var requests: Int?
    public var streamOpens: Int?
    public var streamBreaks: Int?
    public var redraws: Int?
    /// The owner's messages (item 3890): from the tap on Send to the first words of the answer drawn, and to Dot's line
    /// said before them, in milliseconds; and those whose answer was not on screen, which have no time.
    public var answerMs: [Int]?
    public var earlyLineMs: [Int]?
    public var untimedMessages: Int?
    /// A start of the app from nothing (item 4482): until the system had loaded it, to its first frame, and to the first
    /// rows of the chat it opened at or of the chat list, in milliseconds; and whether iOS had started the process before
    /// the tap.
    public var launchLoadMs: Int?
    public var launchFrameMs: Int?
    public var launchChatMs: Int?
    public var launchListMs: Int?
    public var launchPrepared: Bool?
    /// A hang of a second or more (item 4486): how long it was, and where in the code most of its samples found the app.
    public var hangMs: Int?
    public var hangPlaces: [HangPlace]?

    /// The most messages' times a report carries, as the daemon takes them.
    public static let mostTimes: Int = 100

    /// What a report tells. Each kind is sent apart: a daemon from before a kind (items 3890, 4482 and 4486) refuses it, and
    /// with it the whole request.
    enum Kind {
        case measures
        case messages
        case launch
        case hang
    }

    var kind: Kind {
        if launchFrameMs != nil { return .launch }
        if hangMs != nil { return .hang }
        return answerMs != nil || earlyLineMs != nil || untimedMessages != nil ? .messages : .measures
    }

    /// A report with no measure yet: the caller sets those it has.
    public init(source: Source, beginsAt: Double, endsAt: Double, appVersion: String, osVersion: String) {
        self.source = source
        self.beginsAt = beginsAt
        self.endsAt = endsAt
        self.appVersion = String(appVersion.prefix(40))
        self.osVersion = String(osVersion.prefix(40))
    }

    enum CodingKeys: String, CodingKey {
        case source
        case beginsAt = "begins_at"
        case endsAt = "ends_at"
        case appVersion = "app_version"
        case osVersion = "os_version"
        case foregroundS = "foreground_s"
        case backgroundS = "background_s"
        case cpuS = "cpu_s"
        case gpuS = "gpu_s"
        case hangS = "hang_s"
        case launchMs = "launch_ms"
        case peakMemoryMb = "peak_memory_mb"
        case diskWritesMb = "disk_writes_mb"
        case cellularMb = "cellular_mb"
        case wifiMb = "wifi_mb"
        case scrollHitchMsPerS = "scroll_hitch_ms_per_s"
        case crashes
        case hangReports = "hang_reports"
        case cpuExceptions = "cpu_exceptions"
        case diskWriteExceptions = "disk_write_exceptions"
        case openS = "open_s"
        case bytesIn = "bytes_in"
        case bytesOut = "bytes_out"
        case requests
        case streamOpens = "stream_opens"
        case streamBreaks = "stream_breaks"
        case redraws
        case answerMs = "answer_ms"
        case earlyLineMs = "early_line_ms"
        case untimedMessages = "untimed_messages"
        case launchLoadMs = "launch_load_ms"
        case launchFrameMs = "launch_frame_ms"
        case launchChatMs = "launch_chat_ms"
        case launchListMs = "launch_list_ms"
        case launchPrepared = "launch_prepared"
        case hangMs = "hang_ms"
        case hangPlaces = "hang_places"
    }
}

/// The body of `POST /api/phone/metrics`: at most `PhoneReports.most` reports, oldest first.
public struct PhoneReports: Codable, Sendable, Equatable {
    public static let most: Int = 50
    public let reports: [PhoneReport]

    public init(reports: [PhoneReport]) { self.reports = reports }
}

/// `GET /api/phone/metrics`: the last `days` days of this phone's reports, summed (the launch the newest, the memory
/// the highest).
public struct PhoneMetricsSummary: Codable, Sendable, Equatable {
    public let days: Int
    public let reports: Int
    public let lastAt: Double?
    public let appVersion: String?
    public let foregroundMin: Double
    public let cpuS: Double
    public let hangS: Double
    public let launchMs: Double?
    public let peakMemoryMb: Double?
    public let diskWritesMb: Double
    public let cellularMb: Double
    public let wifiMb: Double
    public let crashes: Int
    public let hangReports: Int
    public let cpuExceptions: Int
    public let diskWriteExceptions: Int
    public let openMin: Double
    public let dotInMb: Double
    public let dotOutMb: Double
    public let requests: Int
    public let reconnects: Int
    public let redrawsPerMin: Double?
    /// The owner's messages (item 3890); all `nil` from a daemon before it.
    public let messagesTimed: Int?
    public let messagesUntimed: Int?
    public let answerP50Ms: Double?
    public let answerP95Ms: Double?
    public let earlyLineP50Ms: Double?
    public let earlyLineP95Ms: Double?
    /// The app's starts from nothing (item 4482); `nil` from a daemon before it, and with none in these days.
    public let launchFrameP50Ms: Double?
    public let launchFrameP95Ms: Double?
    public let launchChatP50Ms: Double?
    public let launchChatP95Ms: Double?
    public let launchListP50Ms: Double?
    public let launchListP95Ms: Double?

    enum CodingKeys: String, CodingKey {
        case days
        case reports
        case lastAt = "last_at"
        case appVersion = "app_version"
        case foregroundMin = "foreground_min"
        case cpuS = "cpu_s"
        case hangS = "hang_s"
        case launchMs = "launch_ms"
        case peakMemoryMb = "peak_memory_mb"
        case diskWritesMb = "disk_writes_mb"
        case cellularMb = "cellular_mb"
        case wifiMb = "wifi_mb"
        case crashes
        case hangReports = "hang_reports"
        case cpuExceptions = "cpu_exceptions"
        case diskWriteExceptions = "disk_write_exceptions"
        case openMin = "open_min"
        case dotInMb = "dot_in_mb"
        case dotOutMb = "dot_out_mb"
        case requests
        case reconnects
        case redrawsPerMin = "redraws_per_min"
        case messagesTimed = "messages_timed"
        case messagesUntimed = "messages_untimed"
        case answerP50Ms = "answer_p50_ms"
        case answerP95Ms = "answer_p95_ms"
        case earlyLineP50Ms = "early_line_p50_ms"
        case earlyLineP95Ms = "early_line_p95_ms"
        case launchFrameP50Ms = "launch_frame_p50_ms"
        case launchFrameP95Ms = "launch_frame_p95_ms"
        case launchChatP50Ms = "launch_chat_p50_ms"
        case launchChatP95Ms = "launch_chat_p95_ms"
        case launchListP50Ms = "launch_list_p50_ms"
        case launchListP95Ms = "launch_list_p95_ms"
    }
}

/// The reports to send next: those held, oldest first, at most `PhoneReports.most`, and only of the first's kind
/// (`PhoneReport.Kind`); the rest wait for the next send. Pure.
public func reportsToSend(_ held: [PhoneReport]) -> (send: [PhoneReport], keep: [PhoneReport]) {
    let kind: PhoneReport.Kind? = held.first?.kind
    let send: [PhoneReport] = Array(held.prefix { $0.kind == kind }.prefix(PhoneReports.most))
    return (send, Array(held.dropFirst(send.count)))
}

/// The reports held after `new` joined them: the newest `limit`, oldest first (a phone that cannot reach its Mac for
/// weeks keeps only the latest). Pure.
public func heldReports(_ held: [PhoneReport], adding new: [PhoneReport], limit: Int) -> [PhoneReport] {
    Array((held + new).suffix(limit))
}
