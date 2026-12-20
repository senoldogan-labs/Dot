import DotEngine
import XCTest

@testable import DotNext

/// The day in a new chat (item 3553, slice 1): its gate, its sections and cap, its now line, and the off state
/// reading nothing.
final class HomeDayTests: XCTestCase {
    private func row(_ id: String, section: String, parent: String? = nil) -> ActivityRow {
        ActivityRow(
            id: id, section: section, kind: "run", title: id, detail: "", since: 0, href: "#/runs/\(id)", runId: id,
            status: "done", minutes: nil, tokens: nil, steps: nil, parentRunId: parent, rootThreadId: nil,
            actorId: nil, threadId: nil)
    }

    private func view(waiting: Int = 0, working: Int = 0, recent: Int = 0, due: Int = 0) -> ActivityView {
        ActivityView(
            waiting: (0..<waiting).map { row("w\($0)", section: "waiting") },
            working: (0..<working).map { row("a\($0)", section: "working") }, endedDelegated: [],
            recent: (0..<recent).map { row("r\($0)", section: "recent") },
            due: (0..<due).map { row("d\($0)", section: "due") }, generatedAt: 0)
    }

    func testTheDayStandsOnlyWithItsSwitchAndTheMascotGreeting() {
        XCTAssertTrue(homeDayShown(switchOn: true, mascotGreeting: true))
        XCTAssertFalse(homeDayShown(switchOn: false, mascotGreeting: true), "off, as it starts: no day")
        XCTAssertFalse(homeDayShown(switchOn: true, mascotGreeting: false), "a bot's or team's new chat, or the mascot off: no day")
        XCTAssertFalse(homeDayShown(switchOn: false, mascotGreeting: false))
    }

    func testSectionsKeepTheWebsOrderCapAndDelegatedRule() {
        let whole: ActivityView = ActivityView(
            waiting: [row("w0", section: "waiting"), row("w1", section: "waiting"), row("w2", section: "waiting")],
            working: [row("a0", section: "working"), row("h0", section: "working", parent: "a0")],
            endedDelegated: [], recent: [row("r0", section: "recent")], due: [], generatedAt: 0)
        let sections: [HomeDaySection] = homeDaySections(whole)
        XCTAssertEqual(sections.map(\.key), ["waiting", "working", "recent"], "an empty section stands nowhere")
        XCTAssertEqual(sections[0].capped.map(\.id), ["w0", "w1"], "the strip caps a section at two rows")
        XCTAssertEqual(sections[0].hidden, 1, "the rest stands behind Show N more")
        XCTAssertEqual(sections[1].rows.map(\.id), ["a0"], "a delegated run is no row of its own")
        XCTAssertEqual(homeDaySections(view()), [], "a quiet day has no strip")
    }

    func testTheNowLineCountsTheDayAndSaysAQuietOne() {
        XCTAssertEqual(homeDayNowLine(view()), "A quiet day so far")
        XCTAssertEqual(
            homeDayNowLine(view(waiting: 1, working: 2, recent: 3, due: 1)),
            "2 working · 1 waiting for you · 3 ended today · 1 due today")
        XCTAssertEqual(homeDayNowLine(view(waiting: 2)), "2 waiting for you")
    }

    /// The pin slice 2 extends to the away read: off, the day makes no read at all, so nothing is marked either.
    @MainActor
    func testOffTheDayReadsNothing() async {
        var reads: Int = 0
        let off: ActivityView? = await loadHomeDay(shown: false) {
            reads += 1
            return self.view(waiting: 1)
        }
        XCTAssertNil(off)
        XCTAssertEqual(reads, 0, "with the switch off no activity (and no away) read is made")
        let on: ActivityView? = await loadHomeDay(shown: true) {
            reads += 1
            return self.view(waiting: 1)
        }
        XCTAssertEqual(on?.waiting.count, 1)
        XCTAssertEqual(reads, 1)
    }
}
