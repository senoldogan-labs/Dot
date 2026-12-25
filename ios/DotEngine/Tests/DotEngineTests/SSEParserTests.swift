import Foundation
import XCTest

@testable import DotEngine

final class SSEParserTests: XCTestCase {
    private let stream: String = ": opening\n\nid: 4\nevent: tool_call\ndata: {\"a\":1}\n\n: keepalive\n\nid: 5\nevent: assistant\ndata: one\ndata: two\n\n"

    private func parse(_ chunks: [Data]) -> ([SSEMessage], String?) {
        var parser: SSEParser = SSEParser()
        var all: [SSEMessage] = []
        for chunk in chunks { all += parser.feed(chunk) }
        return (all, parser.lastEventId)
    }

    func testWholeStream() {
        let (messages, last) = parse([Data(stream.utf8)])
        XCTAssertEqual(messages, [
            SSEMessage(event: "tool_call", data: "{\"a\":1}", id: "4"),
            SSEMessage(event: "assistant", data: "one\ntwo", id: "5"),
        ])
        XCTAssertEqual(last, "5")
    }

    func testEveryChunkBoundaryGivesTheSameMessages() {
        let bytes: [UInt8] = Array(stream.utf8)
        let whole: [SSEMessage] = parse([Data(bytes)]).0
        for cut in 0...bytes.count {
            XCTAssertEqual(parse([Data(bytes[..<cut]), Data(bytes[cut...])]).0, whole, "cut at \(cut)")
        }
        XCTAssertEqual(parse(bytes.map { Data([$0]) }).0, whole, "one byte at a time")
    }

    func testAMultiByteCharacterCutInTwoIsReadWhole() {
        let bytes: [UInt8] = Array("data: héllo ✓\n\n".utf8)
        for cut in 0...bytes.count {
            XCTAssertEqual(parse([Data(bytes[..<cut]), Data(bytes[cut...])]).0.first?.data, "héllo ✓", "cut at \(cut)")
        }
    }

    func testAHeartbeatAndTwoMessagesCanShareChunksWithALongIncompleteLine() {
        let words = String(repeating: "a", count: 8_000)
        let (messages, last) = parse([
            Data(": heartbeat\r\n\r\nid: 9\r\ndata: ".utf8),
            Data(words.utf8), Data("\r".utf8),
            Data("\n\r\nevent: phone_ask_ready\ndata: {}\n\n".utf8),
        ])
        XCTAssertEqual(messages, [
            SSEMessage(event: nil, data: words, id: "9"),
            SSEMessage(event: "phone_ask_ready", data: "{}", id: nil),
        ])
        XCTAssertEqual(last, "9")
    }

    func testOnlyAnAcknowledgedQuietStreamUsesTheLongerSilenceLimit() {
        let beat = Heartbeat(last: 100)
        beat.opened(at: 100, quiet: false)
        XCTAssertEqual(beat.deadline, 112)
        beat.opened(at: 100, quiet: true)
        XCTAssertEqual(beat.deadline, 145)
        beat.touch(130)
        XCTAssertEqual(beat.deadline, 175)
    }

    func testCarriageReturnLineEndings() {
        let (messages, _) = parse([Data("id: 1\r\ndata: a\r\n\r\ndata: b\r\rdata: c".utf8)])
        XCTAssertEqual(messages.map(\.data), ["a", "b"])  // "c" is not finished
        // A `\r` that ends a chunk waits for a possible `\n` after it.
        XCTAssertEqual(parse([Data("data: x\r".utf8), Data("\n\r\n".utf8)]).0.map(\.data), ["x"])
    }

    func testTheLastIdSurvivesMessagesWithNone() {
        var parser: SSEParser = SSEParser()
        _ = parser.feed(Data("id: 9\ndata: a\n\n".utf8))
        _ = parser.feed(Data("data: delta\n\n".utf8))
        XCTAssertEqual(parser.lastEventId, "9", "a live delta carries no id: the resume point stays the last stored event")
    }
}
