import Foundation
import XCTest

@testable import DotEngine

final class GalleryTests: XCTestCase {
    func testGalleryDecodesThePageServedByTheDaemon() throws {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appending(path: "Fixtures/chat-gallery-page.json")
        let page = try JSONDecoder().decode(ChatGalleryPage.self, from: Data(contentsOf: file))
        XCTAssertEqual(page.items.count, 1)
        let item = try XCTUnwrap(page.items.first)
        XCTAssertEqual(item.kind, "image")
        XCTAssertEqual(item.name, "pixel.gif")
        XCTAssertEqual(item.size, 34)
        XCTAssertEqual(item.at, 1_700_000_000.25)
        XCTAssertEqual(item.runId, "run_one_01")
        XCTAssertEqual(item.messageId, "e:1")
        XCTAssertEqual(item.source, .path)
        XCTAssertEqual(item.sourceRef, "023a87515f37cdbe56282f3d.gif")
        let query = "thread_id=thr_one_01&item_id=\(item.id)"
        XCTAssertEqual(item.thumbnailURL, "/api/files/thumbnail?\(query)")
        XCTAssertEqual(item.downloadURL, "/api/files/download?\(query)")
        XCTAssertEqual(page.nextBefore, "1700000000.25:\(item.id)")
    }

    func testGalleryGroupsWithoutChangingPageOrderAndSkipsRepeatedRows() throws {
        var listing = GalleryListing()
        listing.append(try page([item("photo-new", kind: "image"), item("video", kind: "video")], before: "next"))
        XCTAssertEqual(listing.nextBefore, "next")
        listing.append(try page([item("video", kind: "video"), item("doc", kind: "file"), item("photo-old", kind: "image")], before: nil))
        XCTAssertEqual(listing.photos.map(\.id), ["photo-new", "photo-old"])
        XCTAssertEqual(listing.files.map(\.id), ["video", "doc"])
        XCTAssertNil(listing.nextBefore)
    }

    func testGalleryStopsAtARepeatedCursorAndMapsASteeredAttachmentToItsMessage() throws {
        var listing = GalleryListing()
        listing.append(try page([item("photo", kind: "image")], before: "next"))
        XCTAssertEqual(listing.items.first?.transcriptAnchors, ["s:123", "u:run_one"])
        listing.append(try page([], before: "next"))
        XCTAssertNil(listing.nextBefore)
    }

    func testGalleryCacheKeepsSeparatePagesAcrossReopensAndRefreshesOnlyOneChat() throws {
        var cache = GalleryCache()
        cache.record(try page([item("first", kind: "image")], before: "next"), for: "chat", after: nil)
        cache.record(try page([item("other", kind: "file")], before: "other-next"), for: "other", after: nil)
        cache.touch("chat")
        cache.record(try page([item("second", kind: "video")], before: nil), for: "chat", after: "next")
        cache.record(try page([item("stale", kind: "image")], before: nil), for: "chat", after: "next")
        XCTAssertEqual(cache["chat"]?.items.map(\.id), ["first", "second"])
        cache.record(try page([], before: nil), for: "chat", after: nil)
        XCTAssertEqual(cache["chat"]?.items, [])
        XCTAssertEqual(cache["other"]?.items.map(\.id), ["other"])
        XCTAssertEqual(cache["other"]?.nextBefore, "other-next")
    }

    func testGalleryCacheEvictsTheLeastRecentlyViewedChat() throws {
        var cache = GalleryCache(capacity: 2)
        let empty = try page([], before: nil)
        cache.record(empty, for: "old", after: nil)
        cache.record(empty, for: "untouched", after: nil)
        cache.touch("old")
        cache.record(empty, for: "new", after: nil)
        XCTAssertNotNil(cache["old"])
        XCTAssertNil(cache["untouched"])
        XCTAssertNotNil(cache["new"])
        cache.remove("old")
        XCTAssertNil(cache["old"])
    }

    func testGalleryDownloadAddressStaysOnThePairedDaemonAndKeepsItsScope() throws {
        XCTAssertEqual(printedAddress(ofDownload: "/api/files/download?thread_id=one&item_id=a%26b")?.map(\.value), ["one", "a&b"])
        XCTAssertNil(printedAddress(ofDownload: "/api/files/image?thread_id=one&item_id=a"), "a page or a picture is not printed")
        XCTAssertNil(printedAddress(ofDownload: "https://elsewhere.test/api/files/download?item_id=a"))
        let address = try XCTUnwrap(galleryDownloadAddress("/api/files/image?thread_id=one&item_id=a%26b"))
        XCTAssertEqual(address.path, "/api/files/image")
        XCTAssertEqual(address.queryItems, [URLQueryItem(name: "thread_id", value: "one"), URLQueryItem(name: "item_id", value: "a&b")])
        XCTAssertNil(galleryDownloadAddress("https://elsewhere.test/api/files/image"))
        XCTAssertNil(galleryDownloadAddress("//elsewhere.test/api/files/image"))
        XCTAssertNil(galleryDownloadAddress("/api/%2E%2E/files/image"))
    }

    private func item(_ id: String, kind: String) -> [String: Any] {
        [
            "id": id, "kind": kind, "name": "\(id).test", "size": 20, "at": 1800, "run_id": "run_one",
            "message_id": "e:123", "source": "attachment", "source_ref": "att_one", "thumbnail_url": NSNull(),
        ]
    }

    private func page(_ items: [[String: Any]], before: String?) throws -> ChatGalleryPage {
        var data: [String: Any] = ["items": items]
        data["next_before"] = before
        return try JSONDecoder().decode(ChatGalleryPage.self, from: JSONSerialization.data(withJSONObject: data))
    }
}
