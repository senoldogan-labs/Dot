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
        let working: WorkNow = .tool(HelperStep(tool: "shell", target: "ls", line: "", at: 0))
        for now: WorkNow in [.queued, .typing, .thinking, working, .handoff(agent: ""), .told("Checking")] {
            XCTAssertFalse(typingShown(now, showsMascot: true, line: .live), "\(now)")
            XCTAssertFalse(typingShown(now, showsMascot: false, line: .live), "\(now)")
            for line: ChatWorkLine in [.none, .fold] {
                XCTAssertTrue(typingShown(now, showsMascot: true, line: line), "\(now)")
                XCTAssertFalse(typingShown(now, showsMascot: false, line: line), "\(now)")
            }
        }
        for now: WorkNow in [.writing, .waitingForYou, .waitingAway, .stopping] {
            for line: ChatWorkLine in [.none, .fold, .live] {
                XCTAssertFalse(typingShown(now, showsMascot: true, line: line), "\(now)")
                XCTAssertFalse(typingShown(now, showsMascot: false, line: line), "\(now)")
            }
        }
    }

    func testOnlyTheLiveLineTakesOverTheThinkingCaption() {
        for now: WorkNow in [.queued, .typing, .thinking] {
            let head = MascotAtWork(now, line: .live)
            XCTAssertFalse(head.showsWords)
            XCTAssertEqual(head.state, .thinking)
            XCTAssertEqual(head.words, mascotStatusWords(now))
            XCTAssertTrue(MascotAtWork(now, line: .none).showsWords)
        }
        XCTAssertTrue(MascotAtWork(.thinking, line: .fold).showsWords)
        let search = HelperStep(tool: "web_search", target: "", line: "", at: 0)
        for now: WorkNow in [.tool(search), .waitingForYou, .waitingAway, .stopping, .writing] {
            XCTAssertTrue(MascotAtWork(now, line: .live).showsWords, "\(now)")
        }
    }

    func testTheLineReflectsTheActualRowNotJustTheStepPreference() {
        for now: WorkNow in [.queued, .typing] {
            XCTAssertEqual(chatWorkLine(now, activity: nil, linesTheWork: false, stepsOpen: false), .live)
            XCTAssertEqual(chatWorkLine(now, activity: nil, linesTheWork: true, stepsOpen: true), .live)
        }
        XCTAssertEqual(chatWorkLine(.thinking, activity: nil, linesTheWork: true, stepsOpen: false), .live)
        XCTAssertEqual(chatWorkLine(.thinking, activity: nil, linesTheWork: true, stepsOpen: true), .fold)
        XCTAssertEqual(chatWorkLine(.thinking, activity: nil, linesTheWork: false, stepsOpen: false), .none)
        XCTAssertEqual(chatWorkLine(.writing, activity: nil, linesTheWork: true, stepsOpen: false), .none)
        let wait = HelperStep(tool: "wait_until", target: "", line: "Checking", at: 0)
        let line = chatWorkLine(.tool(wait), activity: .tool(wait), linesTheWork: true, stepsOpen: true)
        guard case .waiting(_, true) = line else { return XCTFail("An active wait has priority over the fold button") }
        for now: WorkNow in [.waitingForYou, .stopping] {
            XCTAssertEqual(chatWorkLine(now, activity: .tool(wait), linesTheWork: true, stepsOpen: true), .live)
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
