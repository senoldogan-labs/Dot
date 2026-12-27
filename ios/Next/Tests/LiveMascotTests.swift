import UserNotifications
import XCTest
@testable import DotNext

/// The mascot that moves on the Live Activity (item 4343) and stands on a notification (item 4344).
final class LiveMascotTests: XCTestCase {
    private func card(_ status: String, _ kind: String) -> LiveCard {
        LiveCard(.init(active: 1, rows: [DotFleetAttributes.Row(runId: "a", title: "a", agent: "", status: status, kind: kind, line: "", startedAt: 1)]))
    }

    /// At each moment of the loop one picture stands, and only one: the two timers of a place are squares on even seconds.
    func testOnePictureStandsAtATime() {
        func square(_ start: Double, _ now: Double) -> Bool { Int((now - start).rounded(.down)) % 2 == 0 }
        for tick in 0..<(LiveFrames.places * 2) {
            let now: Double = 10 + (Double(tick) + 0.5) / Double(LiveFrames.perSecond)
            let shown: [Int] = (0..<LiveFrames.places).filter { place in
                let (from, until): (Double, Double) = LiveFrames.starts(of: place)
                return square(from, now) && square(until, now)
            }
            XCTAssertEqual(shown, [tick % LiveFrames.places], "\(now)")
        }
        XCTAssertEqual((0..<LiveFrames.places).map(LiveFrames.picture), [0, 1, 2, 3, 4, 5, 6, 7, 8, 7, 6, 5, 4, 3, 2, 1])
    }

    func testEveryPictureAndIconIsThere() {
        for act in LiveAct.allCases {
            for (size, frame) in ["small", "large"].flatMap({ size in (0...8).map { (size, $0) } }) {
                XCTAssertNotNil(UIImage(named: "\(act.rawValue)-\(size)-\(frame)"))
            }
        }
        for (status, kind) in [("waiting", ""), ("done", ""), ("failed", "")] + ["thinking", "answering", "browsing", "searching", "command", "reading", "writing", "mac", "mail", "calendar", "memory", "helpers", "app", "working"].map({ ("working", $0) }) {
            switch LiveIcon.glyph(card(status, kind).lead!) {
            case .own(let name): XCTAssertNotNil(UIImage(named: name), name)
            case .system(let name): XCTAssertNotNil(UIImage(systemName: name), name)
            }
        }
    }

    func testDotDoesWhatTheTaskDoes() {
        XCTAssertEqual(LiveAct(card("working", "browsing")), .search)
        XCTAssertEqual(LiveAct(card("working", "command")), .mac)
        XCTAssertEqual(LiveAct(card("working", "a kind of a newer Mac")), .think)
        XCTAssertEqual(LiveAct(card("waiting", "waiting")), .wait)
        XCTAssertEqual(LiveAct(card("done", "done")), .done)
    }

    /// The title stands where a sender's name does, so it must be the words the push named.
    func testANoticeKeepsItsWords() async {
        let content = UNMutableNotificationContent()
        content.userInfo = ["aps": ["alert": ["title-loc-key": "A task is done"]], "route": "#/runs/a"]
        XCTAssertEqual(NoticeFace.title(content, bundle: .main), String(localized: "A task is done"))
        (content.title, content.body, content.categoryIdentifier) = ("Vesper", "Made an image.", "C")
        XCTAssertEqual(NoticeFace.title(content, bundle: .main), "Vesper", "what a private preview wrote")
        let dressed = await NoticeFace.dressed(content)
        XCTAssertEqual(dressed.title, "Vesper")
        XCTAssertEqual(dressed.body, "Made an image.")
        XCTAssertEqual(dressed.categoryIdentifier, "C")
        XCTAssertEqual(dressed.userInfo["route"] as? String, "#/runs/a", "a tap still opens the chat")
    }
}
