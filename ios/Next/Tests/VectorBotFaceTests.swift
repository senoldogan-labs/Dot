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

    func testOnlyTheDarkInkBodyNeedsCutoutEyes() {
        for colour in BotColour.allCases {
            XCTAssertEqual(colour.needsCutoutEyes(in: .light), colour == .ink)
            XCTAssertFalse(colour.needsCutoutEyes(in: .dark))
        }
    }
}
