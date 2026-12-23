import ActivityKit
import Foundation

/// The key the daemon keeps the activity's token under, `FLEET_ID` in `notify/apns.py`.
let fleetActivityId: String = "fleet"

/// The one Live Activity of the phone (item 1093): each of the owner's runs a row of it.
/// Shared by the app and the widget extension.
///
/// The app opens it (item 1096) and the daemon updates it by push: `attributes-type` is `DotFleetAttributes`, and `attributes` and
/// `content-state` carry exactly these camelCase keys. Renaming a property breaks the daemon's payloads.
struct DotFleetAttributes: ActivityAttributes {
    /// One run as a row.
    struct Row: Codable, Hashable {
        var runId: String
        /// What the run is about, one line.
        var title: String
        /// Who works on it: Dot, or one of the owner's agents.
        var agent: String
        /// `working`, `waiting`, `done` or `failed`.
        var status: String
        /// What the run does now (item 1004): `thinking`, `browsing`, `command`…
        var kind: String
        /// The words of what it does now, or of how it ended.
        var line: String
        /// When the run started, in epoch seconds.
        var startedAt: Double
    }

    struct ContentState: Codable, Hashable {
        /// How many runs are at work, waiting for the owner or not.
        var active: Int
        /// The runs at work first, then those that ended last; at most four.
        var rows: [Row]
    }

    /// The key the daemon keeps the activity's token under: always `fleet`.
    var fleetId: String
    /// The pairing a card the daemon started is for (item 3657); `nil` on the app's own card and an older daemon's.
    var phone: String? = nil
}

extension DotFleetAttributes.ContentState {
    /// How long a row is new (item 3246): a card the daemon just started by push may show a run the app's list has not
    /// heard of yet.
    static let newRowSeconds: Double = 60
    /// How long a card may go without word from the Mac before iOS calls it stale: `STALE_AFTER_S` in `notify/apns.py`.
    static let staleSeconds: Double = 4 * 3600

    /// Whether a card showing this state may be left over (items 3246 and 3745): none of its rows is one of the runs at
    /// work the app's live list names (`running`), and none started in the last `newRowSeconds`. The daemon ends the card
    /// by push, and an end that never reached the phone left it saying "Working" for hours. The list names no task Dot
    /// started from a chat in one of its own, so the Mac is asked before such a card is ended.
    func mayBeLeftOver(running: Set<String>, at now: Double) -> Bool {
        !rows.contains { running.contains($0.runId) || now - $0.startedAt < Self.newRowSeconds }
    }

    /// The runs the card says are at work.
    var workingRuns: [String] {
        rows.filter { $0.status == "working" || $0.status == "waiting" }.map(\.runId)
    }

    /// The run a tap on the card opens: the one that waits for the owner first (it asks something), else one at work, else
    /// the first row. `nil` for a card with no row yet.
    var tapRunId: String? {
        rows.first { $0.status == "waiting" }?.runId ?? rows.first { $0.status == "working" }?.runId ?? rows.first?.runId
    }
}

extension DotFleetAttributes {
    /// The app group's key that says the widget may draw what a card carries (item 3725). Absent until the app says so,
    /// and the card is drawn generic until then: the Mac may not have heard that Private task previews are on.
    static let detailAllowed: String = "liveCardDetailAllowed"
}

extension DotFleetAttributes.ContentState {
    /// The card with no chat title, bot name or step: the rows the Mac sends a phone with previews on
    /// (`_generic_fleet`, notify/apns_watch.py).
    var generic: DotFleetAttributes.ContentState {
        DotFleetAttributes.ContentState(active: active, rows: rows.map { row in
            let line: String =
                switch row.status {
                case "waiting": "Waiting for you"
                case "done": "Done"
                case "failed": "Failed"
                default: "Working"
                }
            return DotFleetAttributes.Row(
                runId: row.runId, title: "Dot", agent: "", status: row.status, kind: row.status, line: line,
                startedAt: row.startedAt)
        })
    }

    /// What the widget draws, by the app group's `shared` defaults.
    func drawn(_ shared: UserDefaults?) -> DotFleetAttributes.ContentState {
        shared?.bool(forKey: DotFleetAttributes.detailAllowed) == true ? self : generic
    }
}
