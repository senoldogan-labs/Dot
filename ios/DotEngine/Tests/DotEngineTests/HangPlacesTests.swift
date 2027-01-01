import XCTest

@testable import DotEngine

/// Item 4486: where the app stood as it hung, from MetricKit's call stacks.
final class HangPlacesTests: XCTestCase {
    private func call(_ binary: String, _ offset: Int, samples: Int, address: Int = 0, _ inner: [String] = []) -> String {
        // The calls inside come first here: a report's keys have no order of their own.
        let calls: String = inner.isEmpty ? "" : "\"subFrames\" : [\(inner.joined(separator: ", "))], "
        return "{\(calls)\"binaryUUID\" : \"70B89F27-1634-3580-A695-57CDB41D7743\", \"offsetIntoBinaryTextSegment\" : \(offset), "
            + "\"sampleCount\" : \(samples), \"binaryName\" : \"\(binary)\", \"address\" : \(address)}"
    }

    private func report(hung: [String], other: [String] = [], marked: Bool = true) -> Data {
        Data(
            """
            {"callStackTree" : {"callStackPerThread" : true, "callStacks" : [
              {"threadAttributed" : false, "callStackRootFrames" : [\(other.joined(separator: ", "))]},
              {"threadAttributed" : \(marked), "callStackRootFrames" : [\(hung.joined(separator: ", "))]}]}}
            """.utf8)
    }

    func testTheWayMostSamplesWentIsTold() {
        let busy: String = call("DotNext", 300, samples: 14, [call("SwiftUI", 41, samples: 2), call("SwiftUI", 42, samples: 12)])
        let hung: String = call("UIKitCore", 7, samples: 20, [call("DotNext", 200, samples: 6), busy])
        XCTAssertEqual(
            hangPlaces(in: report(hung: [hung], other: [call("DotNext", 999, samples: 50)]), app: "DotNext"),
            [
                HangPlace(binary: "UIKitCore", at: 7, samples: 20), HangPlace(binary: "DotNext", at: 300, samples: 14),
                HangPlace(binary: "SwiftUI", at: 42, samples: 12),
            ], "the thread that hung, and not the one beside it")
    }

    func testWhereNoThreadIsMarkedTheOneFoundMostIsTold() {
        let told: [HangPlace] = hangPlaces(
            in: report(hung: [call("DotNext", 8, samples: 9)], other: [call("libsystem_kernel.dylib", 5, samples: 2)], marked: false), app: "DotNext")
        XCTAssertEqual(told, [HangPlace(binary: "DotNext", at: 8, samples: 9)])
    }

    func testOurOwnCallsAndTheLastOnesAreKept() {
        // From the inside out: 30 of the system's, one of ours, 30 of the system's, one of ours and the run loop.
        var way: String = call("SwiftUI", 1, samples: 9)
        for depth in 2...62 { way = call([31, 62].contains(depth) ? "DotNext" : "SwiftUI", depth, samples: 9, [way]) }
        let told: [HangPlace] = hangPlaces(in: report(hung: [call("UIKitCore", 70, samples: 9, [way])]), app: "DotNext", ends: 3)
        XCTAssertEqual(told.map(\.at), [62, 31, 3, 2, 1])
        XCTAssertEqual(hangPlaces(in: report(hung: [way]), app: "DotNext", ends: 3, most: 4).map(\.at), [31, 3, 2, 1], "the innermost")
    }

    /// The system's own JSON readers refuse a text this deep.
    func testAStackOfAThousandCallsIsRead() {
        var way: String = call("DotNext", 1, samples: 1)
        for depth in 2...1000 { way = call("SwiftUI", depth, samples: 1, [way]) }
        XCTAssertThrowsError(try JSONSerialization.jsonObject(with: report(hung: [way])))
        XCTAssertEqual(hangPlaces(in: report(hung: [way]), app: "DotNext", ends: 2).map(\.at), [2, 1])
    }

    func testAnOffsetThatIsWhereTheBinaryWasLoadedIsTakenOffTheAddress() {
        let hung: String = call("DotNext", 4_310_450_176, samples: 3, address: 4_310_450_176 + 165_304)
        XCTAssertEqual(hangPlaces(in: report(hung: [hung]), app: "DotNext"), [HangPlace(binary: "DotNext", at: 165_304, samples: 3)])
    }

    /// The same line stands in tests/unit/test_phone_hangs.py, where the Mac reads it.
    func testAHangIsToldInTheFormTheMacTakesAndInARequestOfItsOwn() throws {
        var told: PhoneReport = PhoneReport(source: .metrickit, beginsAt: 10, endsAt: 20, appVersion: "1", osVersion: "iOS 27.2")
        told.hangMs = 2400
        told.hangPlaces = [HangPlace(binary: "DotNext", at: 165_304, samples: 9)]
        let encoder: JSONEncoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        XCTAssertEqual(
            String(decoding: try encoder.encode(told), as: UTF8.self),
            #"{"app_version":"1","begins_at":10,"ends_at":20,"hang_ms":2400,"hang_places":[{"at":165304,"binary":"DotNext","samples":9}],"os_version":"iOS 27.2","source":"metrickit"}"#)
        let counts: PhoneReport = PhoneReport(source: .metrickit, beginsAt: 10, endsAt: 20, appVersion: "1", osVersion: "iOS 27.2")
        XCTAssertEqual(reportsToSend([counts, told]).send, [counts], "an older Mac refuses the whole request that holds a hang")
    }

    func testWhatIsNoReportHasNoPlaces() {
        for text in ["", "no", "{}", "}", "{\"callStackTree\" : {", "{\"callStackTree\" : {\"callStacks\" : []}}", "{\"a"] {
            XCTAssertEqual(hangPlaces(in: Data(text.utf8), app: "DotNext"), [], text)
        }
    }
}
