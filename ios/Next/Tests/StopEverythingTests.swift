import DotEngine
import XCTest

@testable import DotNext

final class StopEverythingTests: XCTestCase {
    /// Items 3946 and 4147: one read at a time and one more for whatever asked meanwhile, and no answer undoes what
    /// the owner changed while it was on its way.
    func testAnOldAnswerUndoesNoPressOfTheStop() throws {
        func stopped(_ engaged: Bool) throws -> Loadable<FailsafeState> {
            .loaded(try JSONDecoder().decode(FailsafeState.self, from: Data(#"{"engaged":\#(engaged)}"#.utf8)))
        }
        let on: Loadable<FailsafeState> = try stopped(true)
        let off: Loadable<FailsafeState> = try stopped(false)
        var read: FailsafeRead = FailsafeRead()
        let first: Int = try XCTUnwrap(read.ask())
        XCTAssertNil(read.ask(), "one read at a time")
        XCTAssertNil(read.ask())
        XCTAssertTrue(read.take(on, asked: first), "one more for all that asked meanwhile")
        XCTAssertEqual(read.state.value?.engaged, true, "a slow answer lands although more was asked for")
        let before: Int = try XCTUnwrap(read.ask())
        read.state = off
        XCTAssertFalse(read.take(on, asked: before))
        XCTAssertEqual(read.state.value?.engaged, false, "the owner's own press stands")
        let failing: Int = try XCTUnwrap(read.ask())
        XCTAssertFalse(read.take(.failed(.unreachable), asked: failing))
        XCTAssertEqual(read.state.value?.engaged, false, "a failure leaves what was read")
    }
}
