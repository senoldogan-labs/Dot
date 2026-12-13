import DotEngine
import UIKit
import XCTest

@testable import DotNext

/// Dot's mascot (item 3009): the state it shows follows what the live line says the run does, the run's end and the
/// owner's words, as the web's `mascotState` does; the status word and the typing bubble follow the same work; only a busy
/// state breathes; every state has its picture.
final class MascotTests: XCTestCase {
    func testARunAtWorkThinksOnItsModelsTurnWaitsOnTheOwnerAndWorksAtTheRest() {
        for now: WorkNow in [.queued, .typing, .thinking] {
            XCTAssertEqual(mascotState(working: now), .thinking, "\(now)")
        }
        let step: HelperStep = HelperStep(tool: "shell", target: "ls", line: "", at: 0)
        for now: WorkNow in [.tool(step), .handoff(agent: ""), .told("Checking"), .writing] {
            XCTAssertEqual(mascotState(working: now), .working, "\(now)")
        }
        XCTAssertEqual(mascotState(working: .waitingForYou), .waiting)
        XCTAssertEqual(mascotState(working: .waitingAway), .waiting)
        XCTAssertEqual(mascotState(working: .stopping), .idle)
    }

    func testARunThatIsOverIsDoneWaitsOrRestsAndListensWhileTheOwnerWrites() {
        XCTAssertEqual(mascotState(endedAs: "done", composing: false), .done)
        XCTAssertEqual(mascotState(endedAs: "waiting", composing: false), .waiting)
        XCTAssertEqual(mascotState(endedAs: "failed", composing: false), .idle)
        XCTAssertEqual(mascotState(endedAs: nil, composing: false), .idle)
        XCTAssertEqual(mascotState(endedAs: "done", composing: true), .listening)
    }

    func testTheStatusWordSaysTheKindOfWorkAndATypingBubbleOnlyWhileDotIsAtItsOwnWork() {
        XCTAssertEqual(mascotStatusWords(.thinking), "💭 Thinking")
        XCTAssertEqual(mascotStatusWords(.tool(HelperStep(tool: "web_search", target: "", line: "", at: 0))), "🔎 Searching")
        XCTAssertEqual(mascotStatusWords(.tool(HelperStep(tool: "generate_image", target: "", line: "", at: 0))), "🎨 Drawing")
        XCTAssertEqual(mascotStatusWords(.tool(HelperStep(tool: "browser_click", target: "", line: "", at: 0))), "🌐 Browsing")
        XCTAssertEqual(mascotStatusWords(.tool(HelperStep(tool: "shell", target: "ls", line: "", at: 0))), "⚙️ Working")
        XCTAssertEqual(mascotStatusWords(.waitingForYou), "🙋 Waiting for you")
        XCTAssertTrue(typingShown(.typing, showsMascot: true))
        XCTAssertFalse(typingShown(.typing, showsMascot: false))
        let working: WorkNow = .tool(HelperStep(tool: "shell", target: "ls", line: "", at: 0))
        XCTAssertTrue(typingShown(working, showsMascot: true))
        XCTAssertFalse(typingShown(working, showsMascot: false))
        for now: WorkNow in [.writing, .waitingForYou, .waitingAway, .stopping] {
            XCTAssertFalse(typingShown(now, showsMascot: true), "\(now)")
            XCTAssertFalse(typingShown(now, showsMascot: false), "\(now)")
        }
    }

    func testOnlyABusyStateBreathes() {
        XCTAssertEqual(DotNext.MascotState.allCases.filter(mascotBreathes), [.thinking, .working, .listening])
    }

    func testEveryStateHasItsPicture() {
        for state in DotNext.MascotState.allCases {
            XCTAssertNotNil(UIImage(named: state.imageName), state.imageName)
        }
    }
}
