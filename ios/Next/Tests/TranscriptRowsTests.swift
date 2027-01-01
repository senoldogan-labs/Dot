import SwiftUI
import XCTest

@testable import DotEngine
@testable import DotNext

/// Item 4470: while the phone was busy, each drawing of a chat's screen drew every row in sight again, though none showed anything
/// else. SwiftUI compares the bytes of two values until it has made ready, on a queue in the background, how to compare their type.
@MainActor
final class TranscriptRowsTests: XCTestCase {
    @Observable
    final class Page {
        var drawings: Int = 0
        var words: String = "The list of November is paid."
    }

    private struct Screen: View {
        let page: Page
        @State private var rows: TranscriptRows = TranscriptRows()

        var body: some View {
            let _ = page.drawings
            VStack {
                ForEach(0..<8, id: \.self) { id in
                    rows.row(shows(id, id == 3 ? page.words : "Line \(id) of the list is paid.")) { Text(verbatim: $0.block.id) }
                }
            }
        }
    }

    override func tearDown() async throws { RowMeter.drawn = nil }

    func testARowThatShowsTheSameIsTheSameToTheByte() {
        let rows: TranscriptRows = TranscriptRows()
        func row(_ text: String) -> some View {
            let shows: RowShows = shows(1, text)
            return rows.row(shows) { _ in Text(verbatim: shows.thread) }
        }
        /// The row on the screen and the one made anew, both there at once.
        func same<Row: View>(_ drawn: Row, _ made: Row) -> Bool {
            withExtendedLifetime((drawn, made)) { withUnsafeBytes(of: drawn) { Array($0) } == withUnsafeBytes(of: made) { Array($0) } }
        }
        let drawn = row("The list of November is paid.")
        XCTAssertTrue(same(drawn, row("The list of November is paid.")))
        XCTAssertFalse(same(drawn, row("The list of November is not paid.")))
    }

    /// How a screen draws its rows holds that screen, and so what hands them out: a chat that is left is let go all the same.
    func testAScreenThatIsLeftIsLetGo() {
        weak var held: TranscriptRows?
        do {
            let rows: TranscriptRows = TranscriptRows()
            held = rows
            let row = rows.row(shows(1, "The list of November is paid.")) { shown in
                withExtendedLifetime(rows) { Text(verbatim: shown.thread) }
            }
            withExtendedLifetime(row) { XCTAssertNotNil(held) }
        }
        XCTAssertNil(held)
    }

    private func shown(_ view: some View) throws -> UIWindow {
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: view)
        window.makeKeyAndVisible()
        window.layoutIfNeeded()
        return window
    }

    func testADrawingOfTheScreenDrawsTheRowThatShowsSomethingElse() throws {
        let page: Page = Page()
        RowMeter.drawn = [:]
        let window: UIWindow = try shown(Screen(page: page))
        defer { window.isHidden = true }
        XCTAssertEqual(RowMeter.drawn?.count, 8, "each row is drawn as the screen comes")
        func drawn(by change: () -> Void) -> [String: Int]? {
            RowMeter.drawn = [:]
            change()
            RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.1))
            return RowMeter.drawn
        }
        XCTAssertEqual(drawn { page.drawings += 1 }, [:])
        XCTAssertEqual(drawn { page.words = "The list of November is not paid." }, ["a:3": 1])
    }
}

/// As the screen makes it at each drawing: nothing of it is an object there was before.
@MainActor private func shows(_ id: Int, _ text: String) -> RowShows {
    RowShows(
        block: .item(.answer(id: "a:\(id)", text: text.map(String.init).joined(), writing: false, endedAt: nil)), thread: "thr_of_the_rows",
        facts: RowFacts())
}
