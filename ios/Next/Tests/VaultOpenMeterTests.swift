#if DEBUG
    import XCTest

    @testable import DotNext

    @MainActor
    final class VaultOpenMeterTests: XCTestCase {
        func testLeavingBeforeTheFrameCannotFulfilThisOrALaterOpen() throws {
            let meter = VaultOpenMeter(clock: { 100 })
            meter.transition(from: [], to: [.access])
            XCTAssertEqual(meter.round, 0)
            meter.transition(from: [.access], to: [.access, .vault])
            meter.transition(from: [.access, .vault], to: [.access])
            meter.drew(round: 1, at: 101)
            XCTAssertNil(meter.drawnRound, "a removed header cannot produce a receipt")
            XCTAssertNil(meter.receipt)

            meter.transition(from: [.access], to: [.access, .vault])
            meter.madeLogin("first")
            meter.madeLogin("first") // Re-evaluating the same visible row is not an eager second row.
            meter.drew(round: 1, at: 101)
            XCTAssertNil(meter.drawnRound, "a callback from a previous push must not finish the new one")
            meter.drew(round: 2, at: 101)
            for index in 1...197 { meter.madeLogin("late login \(index)") }
            meter.drew(round: 2, at: 110)
            meter.transition(from: [.access, .vault], to: [.access])
            let receipt = try XCTUnwrap(meter.receipt)
            let fields = receipt.line.split(separator: " ")
            XCTAssertEqual(receipt.round, 2)
            guard fields.count == 6 else { return XCTFail("malformed receipt: \(receipt.line)") }
            XCTAssertEqual(fields[2], "1", "count distinct rows only through the first frame")
            XCTAssertEqual(fields[5], "198", "eagerly constructing the rest after the first frame must still be visible at pop")
            XCTAssertEqual(try XCTUnwrap(Double(fields[1])), 1.0, "a later frame cannot overwrite the first")
        }
    }
#endif
