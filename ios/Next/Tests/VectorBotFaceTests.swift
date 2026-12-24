import DotEngine
import SwiftUI
import UIKit
import XCTest

@testable import DotNext

final class VectorBotFaceTests: XCTestCase {
    func testDotAndOtherBotsKeepEverySavedShapeAndColour() {
        XCTAssertEqual(BotShape.allCases.count, 8)
        XCTAssertEqual(BotColour.allCases.count, 12)
        for shape in BotShape.allCases {
            for colour in BotColour.allCases {
                let saved = AgentLook(shape: shape.rawValue, expression: "calm", colour: colour.rawValue)
                for id in [dotAgentId, "reader"] {
                    let result = botLook(id: id, look: saved)
                    XCTAssertEqual(result.0, shape)
                    XCTAssertEqual(result.1, colour)
                }
            }
        }
        let plain = botLook(id: dotAgentId, look: nil)
        XCTAssertEqual(plain.0, .circle)
        XCTAssertEqual(plain.1, .ink)
    }

    /// A bot without a saved look wears the shape and colour its id's hash picks (FNV-1a over the UTF-16 code units,
    /// eight hues), so it keeps its face across launches and versions.
    func testABotWithoutASavedLookWearsTheHueOfItsIdsHash() {
        let expected: [(id: String, hash: UInt32, shape: BotShape, colour: BotColour)] = [
            ("run-1", 0x3c9d_57fc, .triangle, .blue),
            ("run-2", 0x3f9d_5cb5, .hexagon, .violet),
            ("campaign-7f3a", 0xea3a_c123, .capsule, .teal),
            ("schedule-9", 0x25be_3cbe, .cloud, .pink),
            ("", 0x811c_9dc5, .hexagon, .violet),
            ("\u{DC}n\u{EF}c\u{F6}d\u{E9}-id", 0x7c02_86d4, .triangle, .blue),
        ]
        for row in expected {
            XCTAssertEqual(hueHash(row.id), row.hash, row.id)
            let worn = botLook(id: row.id, look: nil)
            XCTAssertEqual(worn.0, row.shape, row.id)
            XCTAssertEqual(worn.1, row.colour, row.id)
        }
    }

    func testTwoEyesKeepTheSameProportionsFromTheToolMarkToTheProfile() {
        for size: CGFloat in [13, 18, 24, 64] {
            let eyes = FaceEyes(size: size, shape: .circle, pose: .rest)
            XCTAssertEqual(eyes.width, 0.11 * size, accuracy: 0.0001)
            XCTAssertEqual(eyes.height, 0.22 * size, accuracy: 0.0001)
            XCTAssertEqual(eyes.spacing + eyes.width, 0.26 * size, accuracy: 0.0001)
            XCTAssertEqual(eyes.offset.width, 0)
            XCTAssertEqual(eyes.offset.height, -0.02 * size, accuracy: 0.0001)
        }
    }

    func testBlinkAndGlanceMoveTheEyesTogetherNotTheBody() {
        let pose = FacePose(bob: -0.06, glance: 0.07, open: 0.1, turn: 180)
        let eyes = FaceEyes(size: 100, shape: .droplet, pose: pose)
        XCTAssertEqual(eyes.width, 11, accuracy: 0.0001)
        XCTAssertEqual(eyes.height, 2.2, accuracy: 0.0001)
        XCTAssertEqual(eyes.offset.width, 7, accuracy: 0.0001)
        XCTAssertEqual(eyes.offset.height, 12, accuracy: 0.0001)
    }

    @MainActor
    func testEyesContrastWithEveryBodyAcrossThePhoneSurfaces() {
        for variant in PaletteVariant.allCases {
            let light = variant == .light || variant == .lightIncreased
            let scheme: ColorScheme = light ? .light : .dark
            let traits = UITraitCollection(userInterfaceStyle: light ? .light : .dark)
            for colour in BotColour.allCases {
                let body = UIColor(colour.color).resolvedColor(with: traits)
                var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
                XCTAssertTrue(body.getRed(&r, green: &g, blue: &b, alpha: &a))
                let rgb = RGB(red: Double(r), green: Double(g), blue: Double(b))
                for theme in AppTheme.allCases {
                    let p = Palette.of(theme, variant)
                    for ground in [p.ground, p.card, p.nested, p.sheet, p.glassFallback] {
                        let eye = colour.needsCutoutEyes(in: scheme) ? ground : RGB(hex: 0)
                        XCTAssertGreaterThanOrEqual(Contrast.ratio(eye, rgb), 3, "\(theme) \(variant) \(colour)")
                    }
                }
            }
        }
    }

    /// Item 3698: at the size of a symbol each shape has about the circle's weight and stays inside its square.
    func testAtTheSizeOfASymbolEveryShapeHasTheCirclesWeight() {
        func area(_ shape: BotShape, scale: Double) -> Double { shape.radii.reduce(0) { $0 + pow($1 * scale, 2) } }
        let circle: Double = area(.circle, scale: 1)
        XCTAssertEqual(BotShape.circle.markScale, 1, accuracy: 0.0001)
        for shape in BotShape.allCases {
            XCTAssertLessThanOrEqual((shape.radii.max() ?? 0) * shape.markScale, ProfileShape.reach + 0.0001, "\(shape) leaves its square")
            let before: Double = abs(area(shape, scale: 1) - circle)
            XCTAssertLessThanOrEqual(abs(area(shape, scale: shape.markScale) - circle), before + 0.0001, "\(shape)")
        }
        XCTAssertGreaterThan(BotShape.triangle.markScale, 1)
        XCTAssertLessThan(BotShape.squircle.markScale, 1)
    }

    /// Item 3970: a mark beside the work log's symbols keeps the small treatment at every text size. Its size is
    /// the tool symbols' 17 pt scaled with the footnote text, so it crosses `markSize` a quarter of the way up
    /// the text sizes; the shape's weight and the small body colour must not fall away there. A face that is no
    /// mark keeps the size's own rule, so a picture of a face is drawn as before. Both halves are asserted on
    /// the helpers the drawing itself fills from (`radii`, `bodyColour`), the colour resolved in light and dark.
    @MainActor
    func testAMarkKeepsTheSmallTreatmentPastTheMarkSize() {
        let below: CGFloat = SymbolContext.tool.iconSize
        let above: CGFloat = BotFaceDrawing.markSize * 2
        XCTAssertLessThan(below, BotFaceDrawing.markSize)
        for shape in BotShape.allCases {
            XCTAssertTrue(BotFaceDrawing.isSmall(size: below, mark: true), "\(shape)")
            XCTAssertTrue(BotFaceDrawing.isSmall(size: above, mark: true), "\(shape)")
            XCTAssertEqual(
                BotFaceDrawing.radii(of: shape, size: below, mark: true),
                BotFaceDrawing.radii(of: shape, size: above, mark: true), "\(shape) jumps at the mark size")
            XCTAssertEqual(
                BotFaceDrawing.radii(of: shape, size: above, mark: true),
                shape.radii.map { $0 * shape.markScale }, "\(shape) loses the circle's weight")
            XCTAssertTrue(BotFaceDrawing.isSmall(size: below, mark: false), "\(shape)")
            XCTAssertFalse(BotFaceDrawing.isSmall(size: above, mark: false), "\(shape)")
            XCTAssertEqual(BotFaceDrawing.radii(of: shape, size: above, mark: false), shape.radii, "\(shape)")
        }
        for colour in BotColour.allCases {
            for style in [UIUserInterfaceStyle.light, .dark] {
                let traits = UITraitCollection(userInterfaceStyle: style)
                func resolved(_ drawn: Color) -> UIColor { UIColor(drawn).resolvedColor(with: traits) }
                XCTAssertEqual(
                    resolved(BotFaceDrawing.bodyColour(of: colour, size: above, mark: true)),
                    resolved(colour.smallColor), "\(colour) \(style) loses the small colour past the mark size")
                XCTAssertEqual(
                    resolved(BotFaceDrawing.bodyColour(of: colour, size: below, mark: true)),
                    resolved(colour.smallColor), "\(colour) \(style)")
                XCTAssertEqual(
                    resolved(BotFaceDrawing.bodyColour(of: colour, size: above, mark: false)),
                    resolved(colour.color), "\(colour) \(style) a face that is no mark keeps its own colour")
            }
        }
    }

    /// The eyes stay visible on the darker bodies of the small faces.
    func testTheEyesOfASmallFaceReadOnItsBody() {
        for theme in AppTheme.allCases {
            for variant in PaletteVariant.allCases {
                let palette = Palette.of(theme, variant)
                for colour in BotColour.allCases where !(colour == .ink && !palette.isDark) {
                    XCTAssertGreaterThanOrEqual(Contrast.ratio(RGB(hex: 0), palette.smallBody(colour)), 3, "\(theme) \(variant) \(colour)")
                }
            }
        }
    }

    func testDotsLookIsKeptForTheNextLaunch() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        XCTAssertNil(DotLookStore.read(defaults))
        let look = AgentLook(shape: "cloud", expression: "calm", colour: "green")
        DotLookStore.write(look, defaults)
        XCTAssertEqual(DotLookStore.read(defaults), look)
        DotLookStore.write(nil, defaults)
        XCTAssertNil(DotLookStore.read(defaults))
    }

    /// Item 4108: each size Dot is drawn at takes the smallest cut that holds it, and each cut is in the app.
    func testDotsPortraitOfEverySizeIsInTheApp() {
        XCTAssertEqual(dotPortraitName(size: 16), "DotPortrait16")
        XCTAssertEqual(dotPortraitName(size: 18), "DotPortrait20")
        XCTAssertEqual(dotPortraitName(size: 44), "DotPortrait44")
        XCTAssertEqual(dotPortraitName(size: 200), "DotPortrait132")
        for side in dotPortraitSizes {
            XCTAssertNotNil(UIImage(named: "DotPortrait\(side)"), "the cut of \(side) points")
        }
    }

    func testOnlyTheDarkInkBodyNeedsCutoutEyes() {
        for colour in BotColour.allCases {
            XCTAssertEqual(colour.needsCutoutEyes(in: .light), colour == .ink)
            XCTAssertFalse(colour.needsCutoutEyes(in: .dark))
        }
    }
}
