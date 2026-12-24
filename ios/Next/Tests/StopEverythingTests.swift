import DotEngine
import XCTest

@testable import DotNext

final class StopEverythingTests: XCTestCase {
    /// Item 3946: a read no longer ends with its page, so only the newest answer counts, and none undoes what the owner
    /// changed while it was on its way.
    func testAnOldAnswerUndoesNoPressOfTheStop() throws {
        func stopped(_ engaged: Bool) throws -> Loadable<FailsafeState> {
            .loaded(try JSONDecoder().decode(FailsafeState.self, from: Data(#"{"engaged":\#(engaged)}"#.utf8)))
        }
        var read: FailsafeRead = FailsafeRead()
        let older: Int = read.ask()
        let newer: Int = read.ask()
        read.take(try stopped(true), asked: newer)
        read.take(try stopped(false), asked: older)
        XCTAssertEqual(read.state.value?.engaged, true)
        let before: Int = read.ask()
        read.state = try stopped(false)
        read.take(try stopped(true), asked: before)
        XCTAssertEqual(read.state.value?.engaged, false, "the owner's own press stands")
        read.take(.failed(.unreachable), asked: read.ask())
        XCTAssertEqual(read.state.value?.engaged, false, "a failure leaves what was read")
    }
}
