import DotEngine
import SwiftUI
import XCTest
import os

@testable import DotNext

/// Two or more pictures of one message or result stand as one compact stack; a single picture keeps its own tile.
/// Videos, sounds and documents stay beside the stack. Tool screenshots stay individual.
final class ChatPictureStackTests: XCTestCase {
    private func file(_ id: String, name: String, kind: String) throws -> AttachedFile {
        let json = #"{"id":"\#(id)","name":"\#(name)","kind":"\#(kind)","size":12}"#
        return try JSONDecoder().decode(AttachedFile.self, from: Data(json.utf8))
    }

    func testOneAttachedPhotoKeepsItsOwnTile() throws {
        let files = [try file("att_one_aaaaaaaaaaaaaaaaaaaaaaaa", name: "harbour.jpg", kind: "image")]
        XCTAssertFalse(chatImagesStandAsStack(files), "a single photo is not a stack")
        XCTAssertEqual(chatImages(of: files).map(\.id), ["att_one_aaaaaaaaaaaaaaaaaaaaaaaa"])
        XCTAssertEqual(chatStackThumbs(chatImages(of: files)).map(\.id), ["att_one_aaaaaaaaaaaaaaaaaaaaaaaa"])
        XCTAssertEqual(chatStackCount(chatImages(of: files)), 1)
    }

    func testTwoOrMorePhotosOfOneMessageStandAsOneStackWithTheActualCount() throws {
        let two = [
            try file("att_a_aaaaaaaaaaaaaaaaaaaaaaaa", name: "shot.jpg", kind: "image"),
            try file("att_b_bbbbbbbbbbbbbbbbbbbbbbbb", name: "shot.jpg", kind: "image"),
        ]
        XCTAssertTrue(chatImagesStandAsStack(two), "two photos of one message stand as one stack")
        XCTAssertEqual(chatImages(of: two).map(\.id), ["att_a_aaaaaaaaaaaaaaaaaaaaaaaa", "att_b_bbbbbbbbbbbbbbbbbbbbbbbb"])
        XCTAssertEqual(chatStackCount(chatImages(of: two)), 2)
        XCTAssertEqual(chatStackThumbs(chatImages(of: two)).count, 2)

        let six = try (1...6).map { try file("att_\($0)_cccccccccccccccccccccccc", name: "page.jpg", kind: "image") }
        XCTAssertTrue(chatImagesStandAsStack(six))
        XCTAssertEqual(chatStackCount(chatImages(of: six)), 6, "the label says how many pictures there are, not how many thumbs show")
        XCTAssertEqual(chatStackThumbs(chatImages(of: six)).map(\.id), six.prefix(3).map(\.id), "the stack shows at most three thumbs, in order")
        XCTAssertEqual(chatImages(of: six).map(\.id), six.map(\.id), "original order and ids stay")
    }

    func testVideosSoundsAndDocumentsStayOutOfTheImageStack() throws {
        let files = [
            try file("att_img1_ffffffffffffffffffffffff", name: "a.jpg", kind: "image"),
            try file("att_vid_gggggggggggggggggggggggg", name: "clip.mp4", kind: "video"),
            try file("att_img2_hhhhhhhhhhhhhhhhhhhhhhhh", name: "b.jpg", kind: "image"),
            try file("att_snd_iiiiiiiiiiiiiiiiiiiiiiii", name: "note.m4a", kind: "audio"),
            try file("att_doc_jjjjjjjjjjjjjjjjjjjjjjjj", name: "notes.md", kind: "file"),
        ]
        XCTAssertEqual(chatImages(of: files).map(\.id), [
            "att_img1_ffffffffffffffffffffffff", "att_img2_hhhhhhhhhhhhhhhhhhhhhhhh",
        ])
        XCTAssertTrue(chatImagesStandAsStack(files))
        XCTAssertEqual(chatFilesBesideImages(files).map(\.id), [
            "att_vid_gggggggggggggggggggggggg",
            "att_snd_iiiiiiiiiiiiiiiiiiiiiiii",
            "att_doc_jjjjjjjjjjjjjjjjjjjjjjjj",
        ], "mixed media keeps videos, sounds and documents visible beside the stack")
    }

    func testMadePicturesOfOneResultStandAsAStackWhileASingleOneDoesNot() {
        XCTAssertFalse(madeImagesStandAsStack(["one.png"]))
        XCTAssertTrue(madeImagesStandAsStack(["one.png", "two.png"]))
        XCTAssertEqual(chatStackThumbs(["a.png", "b.png", "c.png", "d.png"]), ["a.png", "b.png", "c.png"])
        XCTAssertEqual(chatStackCount(["a.png", "b.png", "c.png", "d.png", "e.png", "f.png"]), 6)
    }

    func testTheBrowserOpensOnTheTappedPictureAndFollowsASwipeThenAThumb() {
        let photos = ["p1", "p2", "p3", "p4"]
        XCTAssertEqual(photoBrowserStart(photos: photos, tapped: "p3"), "p3")
        XCTAssertEqual(photoBrowserStart(photos: photos, tapped: "missing"), "p1")
        XCTAssertEqual(photoAfterMove(photos: photos, selected: "p1", by: 1), "p2")
        XCTAssertEqual(photoAfterMove(photos: photos, selected: "p2", by: 1), "p3")
        XCTAssertEqual(photoAfterMove(photos: photos, selected: "p4", by: 1), "p4", "a swipe past the last picture stays")
        XCTAssertEqual(photoAfterMove(photos: photos, selected: "p3", by: -1), "p2")
        XCTAssertEqual(photoChosenFromFilmstrip(photos: photos, tapped: "p4"), "p4")
        XCTAssertEqual(photoActionTarget(selected: "p4"), "p4", "copy, share, save and bookmark apply to the selected picture only")
    }

    func testAZoomedPictureDoesNotPage() {
        XCTAssertTrue(photoPagesWhenFitted(zoomScale: 1, minimumZoomScale: 1, horizontal: true))
        XCTAssertFalse(photoPagesWhenFitted(zoomScale: 2.5, minimumZoomScale: 1, horizontal: true), "a zoomed picture pans")
        XCTAssertFalse(photoPagesWhenFitted(zoomScale: 1, minimumZoomScale: 1, horizontal: false), "a vertical pull closes rather than pages")
    }

    /// Item 4147: the turned thumbs behind the front one ran past the screen's edge, as the stack took no room for them.
    func testAStackTakesTheRoomItsTurnedThumbsReachInto() {
        let one: CGSize = chatStackReach(side: 96, thumbs: 1)
        XCTAssertEqual(one.width, 0, accuracy: 0.01)
        XCTAssertEqual(one.height, 0, accuracy: 0.01)
        let three: CGSize = chatStackReach(side: 96, thumbs: 3)
        XCTAssertEqual(three.width, 23.4, accuracy: 0.1)
        XCTAssertEqual(three.height, 18.8, accuracy: 0.1)
    }

    /// A Mac that has every picture and writes down which it was asked for.
    private final class PictureMac: URLProtocol, @unchecked Sendable {
        static let key: String = "phone.0123456789ab." + String(repeating: "A", count: 43)
        static let asked: OSAllocatedUnfairLock<[String]> = OSAllocatedUnfairLock(initialState: [])
        static let pixel: Data = Data(
            base64Encoded: "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")!

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url: URL = request.url, let parts: URLComponents = URLComponents(url: url, resolvingAgainstBaseURL: false),
                let answer: HTTPURLResponse = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: nil)
            else { return }
            var body: Data = Data()
            if parts.path == "/api/proof", let nonce: String = parts.queryItems?.first?.value {
                body = Data(#"{"proof":"\#(expectedProof(key: Self.key, nonce: nonce))"}"#.utf8)
            } else if parts.path.hasPrefix("/api/images/") {
                Self.asked.withLock { $0.append(url.lastPathComponent + (parts.query.map { "?" + $0 } ?? "")) }
                body = Self.pixel
            }
            client?.urlProtocol(self, didReceive: answer, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: body)
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    /// Item 4450: the tiles of a stack loaded each stored screenshot whole. A picture that is opened still is.
    @MainActor
    func testAStacksTilesAskForSmallPicturesAndAnOpenedOneForTheWhole() async throws {
        let folder: URL = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString, directoryHint: .isDirectory)
        defer { try? FileManager.default.removeItem(at: folder) }
        PictureMac.asked.withLock { $0 = [] }
        let model: AppModel = AppModel()
        await model.load {
            let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
            configuration.protocolClasses = [PictureMac.self]
            let session: URLSession = URLSession(configuration: configuration)
            let host: DaemonHost = DaemonHost(name: "mac.tail0a1b2.ts.net", origin: URL(string: "https://mac.tail0a1b2.ts.net")!)
            let api: DaemonAPI = DaemonAPI(host: host, key: PictureMac.key, session: session, streamSession: session)
            let asks: PhoneAskLoop = PhoneAskLoop(api: api, handler: PhoneAsks(isOnScreen: PhoneAsks.appIsOnScreen), clock: SystemClock())
            return .ready(
                host, Engine(api: api, folder: folder, link: LinkWatcher(initial: .down), clock: SystemClock(), jitter: { 0 }, phoneAsks: asks), asks)
        }?.value

        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: RunPictureStack(names: ["a.jpg", "b.jpg"]).environment(model))
        window.makeKeyAndVisible()
        for _ in 0..<500 where PictureMac.asked.withLock({ $0.count }) < 2 { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(PictureMac.asked.withLock { $0.sorted() }, ["a.jpg?small=true", "b.jpg?small=true"])

        let opened: UIImage? = await model.image(named: "a.jpg")
        XCTAssertNotNil(opened)
        XCTAssertEqual(PictureMac.asked.withLock { $0.last }, "a.jpg")
        window.isHidden = true
        await model.forget()
    }
}
