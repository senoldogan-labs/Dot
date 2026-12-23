import Foundation
import XCTest

@testable import DotEngine

/// "Mac at a glance" (item 2834): what the daemon's `GET /api/system/stats` says, read into the three rows' words and
/// bars.
final class MacStatsTests: XCTestCase {
    private let gib: Double = 1_073_741_824
    private let gb: Double = 1_000_000_000
    private let english: Locale = Locale(identifier: "en_US")
    private let turkish: Locale = Locale(identifier: "tr_TR")

    private func stats(cpu: Double = 41.6) -> MacStats {
        MacStats(
            cpuPercent: cpu, memoryUsedBytes: Int64(10.3 * gib), memoryTotalBytes: Int64(16 * gib),
            diskFreeBytes: Int64(67.7 * gb), diskTotalBytes: Int64(500 * gb), volume: "Macintosh HD")
    }

    func testTheDaemonsAnswerDecodes() throws {
        let json: String = """
            {"cpu_percent": 41.6, "memory_used_bytes": 11059232972, "memory_total_bytes": 17179869184,
             "disk_free_bytes": 67700000000, "disk_total_bytes": 500000000000, "volume": "Macintosh HD"}
            """
        let read: MacStats = try JSONDecoder().decode(MacStats.self, from: Data(json.utf8))
        XCTAssertEqual(read.cpuPercent, 41.6)
        XCTAssertEqual(read.memoryTotalBytes, 17_179_869_184)
        XCTAssertEqual(read.diskFreeBytes, 67_700_000_000)
        XCTAssertEqual(read.volume, "Macintosh HD")
    }

    func testASizeReadsInTheUnitThatFitsWithOneDecimalAsTheLocaleWritesIt() {
        XCTAssertEqual(MacStatFigures.size(Int64(10.3 * gib), base: 1024, locale: english), "10.3 GB")
        XCTAssertEqual(MacStatFigures.size(Int64(16 * gib), base: 1024, locale: english), "16.0 GB")
        XCTAssertEqual(MacStatFigures.size(Int64(67.7 * gb), base: 1000, locale: english), "67.7 GB")
        XCTAssertEqual(MacStatFigures.size(1_500_000_000_000, base: 1000, locale: english), "1.5 TB")
        XCTAssertEqual(MacStatFigures.size(512 * 1_048_576, base: 1024, locale: english), "512.0 MB")
        XCTAssertEqual(MacStatFigures.size(Int64(10.3 * gib), base: 1024, locale: turkish), "10,3 GB")
    }

    func testTheThreeRowsAreTheLoadTheMemoryUsedAndTheShareOfTheDiskUsed() {
        let rows: MacStatFigures = MacStatFigures(stats(), locale: english)
        XCTAssertEqual(rows.cpuPercent, "42%")
        XCTAssertEqual(rows.cpuRatio, 0.416, accuracy: 1e-9)
        XCTAssertEqual(rows.memoryUsed, "10.3 GB")
        XCTAssertEqual(rows.memoryTotal, "16.0 GB")
        XCTAssertEqual(rows.memoryRatio, 10.3 / 16, accuracy: 1e-6)
        XCTAssertEqual(rows.diskFree, "67.7 GB")
        XCTAssertEqual(rows.diskTotal, "500.0 GB")
        XCTAssertEqual(rows.diskRatio, 1 - 67.7 / 500, accuracy: 1e-6)
        XCTAssertEqual(rows.volume, "Macintosh HD")
    }

    func testThePercentIsWrittenAsTheLocaleWritesIt() {
        XCTAssertEqual(MacStatFigures(stats(), locale: turkish).cpuPercent, "%42")
    }

    func testABarNeverLeavesItsTrackAndAnEmptyWholeIsAnEmptyBar() {
        XCTAssertEqual(MacStatFigures.fraction(5, of: 0), 0)
        XCTAssertEqual(MacStatFigures.fraction(30, of: 20), 1)
        XCTAssertEqual(MacStatFigures.fraction(-1, of: 20), 0)
        XCTAssertEqual(MacStatFigures(stats(cpu: 140), locale: english).cpuRatio, 1)
    }
}
