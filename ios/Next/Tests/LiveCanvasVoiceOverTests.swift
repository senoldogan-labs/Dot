import DotEngine
import SwiftUI
import UIKit
import XCTest

@testable import DotNext

/// What VoiceOver reads of the live picture (item 3969): the picture itself is the one element, saying what it shows
/// and how far it is zoomed, with zoom actions of its own. Before, the label and hint sat on the scroll view, which
/// is no accessibility element, and the picture was marked as none either, so nothing was read at all.
final class LiveCanvasVoiceOverTests: XCTestCase {
    /// SwiftUI builds its accessibility elements only while something reads them (as in `MentionVoiceOverTests`).
    override func setUpWithError() throws {
        let library: UnsafeMutableRawPointer = try XCTUnwrap(dlopen("/usr/lib/libAccessibility.dylib", RTLD_NOW))
        let symbol: UnsafeMutableRawPointer = try XCTUnwrap(dlsym(library, "_AXSSetAutomationEnabled"))
        unsafeBitCast(symbol, to: (@convention(c) (Int32) -> Void).self)(1)
    }

    @MainActor func testThePictureIsTheOneElementAndItsZoomActionsZoomIt() throws {
        let picture: VideoPicture = VideoPicture()
        let window: UIWindow = try hosted(
            LiveCanvasView(
                picture: picture, pictureSize: CGSize(width: 16, height: 10), control: nil, spokenValue: "Your Mac, Live", onWatchTap: {},
                fitToken: 0))
        defer { window.isHidden = true }

        let elements: [NSObject] = spoken(window)
        XCTAssertEqual(elements.count, 1, "VoiceOver stops at the picture alone: \(elements.map { $0.accessibilityLabel ?? "" })")
        XCTAssertTrue(elements.first === picture)
        XCTAssertEqual(picture.accessibilityLabel, "Live picture")
        XCTAssertEqual(picture.accessibilityValue, "Your Mac, Live, 100%")
        XCTAssertEqual(picture.accessibilityHint, "Pinch to zoom, double-tap to zoom in")
        XCTAssertEqual(picture.accessibilityIdentifier, "live.picture")
        XCTAssertTrue(picture.accessibilityTraits.contains(.image))
        XCTAssertTrue(picture.accessibilityTraits.contains(.updatesFrequently))
        let actions: [UIAccessibilityCustomAction] = try XCTUnwrap(picture.accessibilityCustomActions)
        XCTAssertEqual(actions.map(\.name), ["Zoom in", "Zoom out"])

        let canvas: LiveCanvas = try XCTUnwrap(canvas(in: window))
        perform(actions[0])
        XCTAssertEqual(canvas.zoomScale, 1.5, accuracy: 0.001)
        XCTAssertEqual(picture.accessibilityValue, "Your Mac, Live, 150%")
        perform(actions[1])
        XCTAssertEqual(canvas.zoomScale, 1, accuracy: 0.001)
        XCTAssertEqual(picture.accessibilityValue, "Your Mac, Live, 100%")
    }

    @MainActor func testWhileThePageIsHeldThePictureSaysSoAndNamesTheHost() throws {
        let control: StubControl = StubControl()
        let window: UIWindow = try hosted(
            LiveCanvasView(
                picture: UIImageView(), pictureSize: CGSize(width: 16, height: 10), control: control, spokenValue: "example.com",
                onWatchTap: {}, fitToken: 0))
        defer { window.isHidden = true }

        let elements: [NSObject] = spoken(window)
        XCTAssertEqual(elements.count, 1)
        XCTAssertEqual(elements.first?.accessibilityLabel, "Live picture")
        XCTAssertEqual(elements.first?.accessibilityValue, "example.com, 100%")
        XCTAssertEqual(elements.first?.accessibilityHint, "You control this page.")
    }

    @MainActor func testWithNothingToSayYetThePictureReadsItsLabelAlone() throws {
        // The sign-in sheet's host is empty before its first frame: no bare "100%" for a value.
        let window: UIWindow = try hosted(
            LiveCanvasView(
                picture: UIImageView(), pictureSize: CGSize(width: 16, height: 10), control: StubControl(), spokenValue: "",
                onWatchTap: {}, fitToken: 0))
        defer { window.isHidden = true }

        let elements: [NSObject] = spoken(window)
        XCTAssertEqual(elements.count, 1)
        XCTAssertEqual(elements.first?.accessibilityLabel, "Live picture")
        XCTAssertNil(elements.first?.accessibilityValue)
    }

    @MainActor private func hosted(_ view: some View) throws -> UIWindow {
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        let host: UIHostingController = UIHostingController(rootView: view)
        window.rootViewController = host
        window.makeKeyAndVisible()
        host.view.layoutIfNeeded()
        RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.5))
        return window
    }

    /// The elements VoiceOver stops at under `element`, in its order.
    @MainActor private func spoken(_ element: NSObject) -> [NSObject] {
        if element.isAccessibilityElement { return [element] }
        if element.accessibilityElementsHidden { return [] }
        let inside: [NSObject] = (element.accessibilityElements as? [NSObject]) ?? (element as? UIView)?.subviews ?? []
        return inside.flatMap(spoken)
    }

    @MainActor private func canvas(in view: UIView) -> LiveCanvas? {
        if let canvas = view as? LiveCanvas { return canvas }
        for subview in view.subviews {
            if let canvas = canvas(in: subview) { return canvas }
        }
        return nil
    }

    @MainActor private func perform(_ action: UIAccessibilityCustomAction) {
        _ = (action.target as? NSObject)?.perform(action.selector)
    }
}

@MainActor
private final class StubControl: CanvasControl {
    func tap(at place: PictureFraction, clicks: Int) {}
    func scroll(by points: CGVector, at place: PictureFraction, drawnWidth: CGFloat) {}
    func press(_ phase: UIGestureRecognizer.State, at place: PictureFraction, travel: CGFloat) {}
}
