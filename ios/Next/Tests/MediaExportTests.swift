import DotEngine
import PDFKit
import UIKit
import XCTest

@testable import DotNext

@MainActor
final class MediaExportTests: XCTestCase {
    func testACompleteTallReceiptKeepsBothPagesAndThinLinesInTheExport() async throws {
        let size = CGSize(width: 48, height: 3200)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        let image = UIGraphicsImageRenderer(size: size, format: format).image { context in
            UIColor.white.setFill()
            context.fill(CGRect(origin: .zero, size: size))
            UIColor.black.setFill()
            for row in stride(from: 0, to: 3200, by: 2) {
                context.fill(CGRect(x: 0, y: CGFloat(row), width: 48, height: 1))
            }
        }
        let png = try XCTUnwrap(image.pngData())
        let facts = FilePageSize(width: 48, height: 3200)
        let result = try await FileContent.originalPages([facts, facts], named: "receipt.pdf", shown: { _ in }) { _ in png }
        let file = try XCTUnwrap(result?.exportURL)
        defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
        let document = try XCTUnwrap(PDFDocument(url: file))
        XCTAssertEqual(document.pageCount, 2)
        let page = try XCTUnwrap(document.page(at: 1)?.pageRef)
        let box = page.getBoxRect(.mediaBox)
        XCTAssertEqual(box.size, size)
        let width = 48
        var gray = [UInt8](repeating: 255, count: width * 3200)
        let drew = gray.withUnsafeMutableBytes { bytes -> Bool in
            guard let context = CGContext(data: bytes.baseAddress, width: width, height: 3200, bitsPerComponent: 8,
                bytesPerRow: width, space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue)
            else { return false }
            context.drawPDFPage(page)
            return true
        }
        XCTAssertTrue(drew)
        let contrast = (100..<200).map { abs(Int(gray[$0 * width + 24]) - Int(gray[($0 + 1) * width + 24])) }
        XCTAssertGreaterThan(contrast.reduce(0, +) / contrast.count, 180, "thin receipt lines must survive export")
    }

    func testARefusedPageNeverOffersAPartialExport() async throws {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let photo = UIGraphicsImageRenderer(size: CGSize(width: 8, height: 8), format: format).image { context in
            context.fill(CGRect(x: 0, y: 0, width: 8, height: 8))
        }
        let valid = try XCTUnwrap(photo.pngData())
        let facts = FilePageSize(width: 8, height: 8)
        do {
            _ = try await FileContent.originalPages([facts, facts], named: "two.pdf", shown: { _ in }) { $0 == 1 ? valid : Data() }
            XCTFail("missing a page must not produce a shareable PDF")
        } catch {
            XCTAssertTrue(String(describing: error).contains("page 2"), "a broken page is told as broken, not as too large: \(error)")
        }
        let many = [FilePageSize](repeating: facts, count: phonePdfPages + 1)
        let tooMany = try await FileContent.originalPages(many, named: "long.pdf", shown: { _ in }) { _ in valid }
        XCTAssertNil(tooMany?.exportURL, "a PDF over the limit is told as too large")
    }

    /// Item 4356: page 1 stood unseen until the last page had come.
    func testAPageIsShownBeforeTheOnesAfterItHaveCome() async throws {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let photo = UIGraphicsImageRenderer(size: CGSize(width: 8, height: 8), format: format).image { context in
            context.fill(CGRect(x: 0, y: 0, width: 8, height: 8))
        }
        let valid = try XCTUnwrap(photo.pngData())
        let facts = FilePageSize(width: 8, height: 8)
        var shown: [Int] = []
        do {
            _ = try await FileContent.originalPages([facts, facts], named: "two.pdf", shown: { shown.append($0.pageCount) }) {
                $0 == 1 ? valid : Data()
            }
            XCTFail("the second page is broken")
        } catch {
            XCTAssertEqual(shown, [1])
        }
    }

    /// Item 3690: a few pages are on their way at once, and the document has them in their order whichever comes first.
    @MainActor
    func testAPdfsPagesAreAskedForAFewAtATime() async throws {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        func page(_ number: Int) throws -> Data {
            let side: CGFloat = CGFloat(8 * number)
            return try XCTUnwrap(UIGraphicsImageRenderer(size: CGSize(width: side, height: side), format: format).image { $0.fill(CGRect(x: 0, y: 0, width: side, height: side)) }.pngData())
        }
        let bytes: [Data] = try (1...6).map(page)
        let sizes: [FilePageSize] = (1...6).map { FilePageSize(width: Double(8 * $0), height: Double(8 * $0)) }
        var now: Int = 0
        var most: Int = 0
        let result = try await FileContent.originalPages(sizes, named: "six.pdf", shown: { _ in }) { number in
            now += 1
            most = max(most, now)
            // The odd ones come later than the page after them.
            try? await Task.sleep(for: .milliseconds(number.isMultiple(of: 2) ? 5 : 40))
            now -= 1
            return bytes[number - 1]
        }
        let file = try XCTUnwrap(result?.exportURL)
        defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
        let document = try XCTUnwrap(PDFDocument(url: file))
        XCTAssertEqual((0..<document.pageCount).compactMap { document.page(at: $0)?.bounds(for: .mediaBox).width }, sizes.map { CGFloat($0.width) })
        XCTAssertEqual(most, 3)
    }

    func testCancelledThumbnailCannotKeepOrPublishAnOriginal() async throws {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let image = UIGraphicsImageRenderer(size: CGSize(width: 8, height: 8), format: format).image { context in
            context.fill(CGRect(x: 0, y: 0, width: 8, height: 8))
        }
        let bytes = try XCTUnwrap(image.pngData())
        let target = URL.temporaryDirectory.appending(path: UUID().uuidString)
        await Task { @MainActor in
            withUnsafeCurrentTask { $0?.cancel() }
            let display = await ImageSizing.preparedMediaPreview(bytes, longest: 64)
            XCTAssertNil(display)
            do throws(DaemonRequestError) {
                _ = try FileContent.picture(bytes, named: "cancelled.png", display: display) { _, _ in
                    XCTFail("the cancelled task reached the disk writer")
                    return target
                }
                XCTFail("missing display due to cancellation is not a facts-only original")
            } catch {
                guard case .transport(_, let cause) = error else { return XCTFail("unexpected error: \(error)") }
                XCTAssertEqual(cause.code, .cancelled)
            }
            PreviewState.failed("cancelled").publishIfCurrent { _ in XCTFail("cancelled task replaced the sheet") }
        }.value
        XCTAssertFalse(FileManager.default.fileExists(atPath: target.path))
    }

    func testCancelledDeliveryDropsOnlyItsUndisplayedTemporaryExport() async throws {
        let folder = URL.temporaryDirectory.appending(path: UUID().uuidString)
        let file = folder.appending(path: "receipt.png")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        try Data([1]).write(to: file)
        let facts = ShownFile(path: "receipt.png", relative: nil, name: "receipt.png", size: 1, modified: 0, opens: false, preview: .image)
        await Task { @MainActor in
            withUnsafeCurrentTask { $0?.cancel() }
            PreviewState.ready(facts, .facts("no thumbnail", original: file)).publishIfCurrent { _ in
                XCTFail("a dismissed sheet cannot publish a stale copy")
            }
        }.value
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.path))
    }

    /// Two cards of a chat may copy at once (item 4057): the sheet that is up stands until it is put away.
    func testASecondCopyOfAChatWaitsForTheSheetThatIsUp() async throws {
        let folder: URL = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let shelf: MediaCardShelf = MediaCardShelf()
        let asked: [MediaCardSlot] = ["large.mp4", "small.mp4"].map { MediaCardSlot(key: MediaCardKey(thread: "t", name: $0)) }
        asked.forEach(shelf.copies)
        let (whole, arrive) = AsyncStream<Void>.makeStream()
        let large = asked[0].export.start(.share) {
            for await _ in whole { break }
            return .success(folder.appendingPathComponent("large.mp4"))
        }
        await asked[1].export.start(.share) { .success(folder.appendingPathComponent("small.mp4")) }?.value
        XCTAssertTrue(shelf.presenting("t") === asked[1].export)
        arrive.yield()
        await large?.value
        XCTAssertNotNil(asked[0].export.presentation)
        XCTAssertTrue(shelf.presenting("t") === asked[1].export, "the sheet that is up stays")
        asked[1].export.presentationWillDismiss(try XCTUnwrap(asked[1].export.presentation))
        XCTAssertTrue(shelf.presenting("t") === asked[0].export)
        XCTAssertNil(shelf.presenting("another chat"))
    }

    /// Item 3694: the copies an app left behind go at its next start, and one made since stays.
    func testCopiesLeftFromBeforeTheStartAreRemoved() throws {
        let files = FileManager.default
        let folder = files.temporaryDirectory.appending(path: UUID().uuidString)
        defer { try? files.removeItem(at: folder) }
        let old = folder.appending(path: "old/film.mp4")
        let new = folder.appending(path: "new/film.mp4")
        for file in [old, new] {
            try files.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
            try Data([1]).write(to: file)
        }
        let start = Date()
        try files.setAttributes([.creationDate: start.addingTimeInterval(-60)], ofItemAtPath: old.deletingLastPathComponent().path)
        try files.setAttributes([.creationDate: start.addingTimeInterval(60)], ofItemAtPath: new.deletingLastPathComponent().path)
        removeFileCopies(madeBefore: start, in: folder)
        XCTAssertFalse(files.fileExists(atPath: old.path))
        XCTAssertTrue(files.fileExists(atPath: new.path))
        removeFileCopies(madeBefore: start, in: folder.appending(path: "none"))
    }

    @MainActor
    func testAClosedPreviewLeavesNoCopy() throws {
        let content = try FileContent.picture(Data([1]), named: "receipt.png", display: nil)
        let copy = try XCTUnwrap(content.exportURL)
        let facts = ShownFile(path: "receipt.png", relative: nil, name: "receipt.png", size: 1, modified: 0, opens: false, preview: .image)
        XCTAssertTrue(FileManager.default.fileExists(atPath: copy.path))
        PreviewState.ready(facts, content).removeCopy()
        XCTAssertFalse(FileManager.default.fileExists(atPath: copy.deletingLastPathComponent().path))
    }

    func testMissingDisplayThumbnailStillExportsTheExactOriginal() async throws {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let image = UIGraphicsImageRenderer(size: CGSize(width: 128, height: 8), format: format).image { context in
            context.fill(CGRect(x: 0, y: 0, width: 128, height: 8))
        }
        let bytes = try XCTUnwrap(image.pngData())
        let display = await ImageSizing.preparedMediaPreview(bytes, longest: 64, pixelLimit: 1023)
        XCTAssertNil(display)
        let result = try FileContent.picture(bytes, named: "panorama.png", display: display)
        let file = try XCTUnwrap(result.exportURL)
        defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
        XCTAssertEqual(try Data(contentsOf: file), bytes)
    }
}
