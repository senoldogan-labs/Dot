import DotEngine
import XCTest

@testable import DotNext

/// The row of a standing order (item 2848): the daemon's words read as the web's list says them, whichever the kind,
/// and the wire shape decodes.
final class StandingOrdersTests: XCTestCase {
    private let english: Locale = Locale(identifier: "en_US")
    private let now: Date = Date(timeIntervalSince1970: 1_800_000_000)

    private func order(
        kind: String = "schedule", trigger: String = "time", cron: String? = "0 8 * * *", minutes: Int? = nil, action: String = "run", bot: String? = nil,
        state: String = "on", lastAt: Double? = 1_800_000_000 - 3600, nextAt: Double? = 1_800_000_000 + 3600, note: String = ""
    ) -> StandingOrder {
        StandingOrder(
            ref: "s1", kind: kind, name: "Digest", trigger: trigger, cron: cron, runAt: nil, minutes: minutes, action: action, bot: bot, state: state,
            lastAt: lastAt, nextAt: nextAt, note: note)
    }

    func testTheWireShapeDecodes() throws {
        let json: String = """
            {"id":"w1","kind":"watcher","name":"Landlord","trigger":"mail","cron":null,"run_at":null,"minutes":5,"action":"tell","bot":null,
             "state":"failing","last_at":1799999000.5,"next_at":null,"note":"no token"}
            """
        let decoded: StandingOrder = try JSONDecoder().decode(StandingOrder.self, from: Data(json.utf8))
        XCTAssertEqual(decoded.ref, "w1")
        XCTAssertEqual(decoded.id, "watcher:w1")
        XCTAssertEqual(decoded.minutes, 5)
        XCTAssertEqual(decoded.lastAt, 1_799_999_000.5)
        XCTAssertNil(decoded.nextAt)
        XCTAssertEqual(decoded.note, "no token")
    }

    func testARowSaysWhenItDoesWhatAndWhenItFiredLastAndNext() {
        let app: Bundle = Bundle(for: AppBundleAnchor.self)
        func word(_ key: String.LocalizationValue) -> String { String(localized: key, bundle: app) }
        let on: String = standingOrderLine(order(bot: "Triage"), now: now, locale: english)
        XCTAssertTrue(on.hasPrefix(word("Every day at \("08:00")") + " · " + word("Starts a task as \("Triage")")), on)
        XCTAssertTrue(on.contains("1 hour ago") && on.contains("in 1 hour"), on)
        XCTAssertEqual(standingOrderLine(order(action: "tell", lastAt: nil, nextAt: nil), now: now, locale: english).components(separatedBy: " · ").dropFirst().first, word("Tells you"))
        XCTAssertTrue(standingOrderLine(order(lastAt: nil), now: now, locale: english).contains(word("Has not fired yet")))
    }

    func testAPausedAndAFailingRowSayWhyAndAPausedOneHasNoNext() {
        let app: Bundle = Bundle(for: AppBundleAnchor.self)
        func word(_ key: String.LocalizationValue) -> String { String(localized: key, bundle: app) }
        let paused: String = standingOrderLine(order(state: "paused", nextAt: nil), now: now, locale: english)
        XCTAssertTrue(paused.hasSuffix(word("Paused")), paused)
        XCTAssertFalse(paused.contains("in 1 hour"), paused)
        let failing: String = standingOrderLine(order(state: "failing", note: "failed"), now: now, locale: english)
        XCTAssertTrue(failing.hasSuffix(word("Failing") + " · failed"), failing)
    }

    func testAWatchersWhen() {
        let app: Bundle = Bundle(for: AppBundleAnchor.self)
        func word(_ key: String.LocalizationValue) -> String { String(localized: key, bundle: app) }
        XCTAssertEqual(standingWhenWords(order(kind: "watcher", trigger: "mail", cron: nil, minutes: 5), locale: english), word("Every \(5) minutes"))
        XCTAssertEqual(standingWhenWords(order(kind: "watcher", trigger: "calendar", cron: nil, minutes: 15), locale: english), word("\(15) minutes before an event"))
        XCTAssertEqual(standingWhenWords(order(cron: "0 9 1 * *"), locale: english), "0 9 1 * *", "a cron with no words stands as it is")
    }

    func testEveryTriggerAndKindHasItsOwnWordsAndOnlySchedulesEditOnThePhone() {
        let triggers: [String] = ["time", "mail", "calendar", "github", "check", "web_change"]
        let kinds: [String] = ["schedule", "loop", "brief", "checkin", "watcher"]
        XCTAssertEqual(Set(triggers.map(standingTriggerWords)).count, triggers.count)
        XCTAssertEqual(Set(kinds.map(standingKindWords)).count, kinds.count)
        XCTAssertTrue((triggers.map(standingTriggerWords) + kinds.map(standingKindWords)).allSatisfy { !$0.contains("_") && $0 != $0.lowercased() })
        XCTAssertEqual(kinds.filter(standingEditsOnPhone), ["schedule", "loop", "brief", "checkin"])
    }
}
