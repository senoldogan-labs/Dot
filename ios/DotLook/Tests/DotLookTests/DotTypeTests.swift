import SwiftUI
import Testing
@testable import DotLook

/// The scale is the one the iPhone app already draws with: sizes rise role by role, every line height clears its
/// size, code and metadata are the monospaced roles, and the line spacing lands a line on the role's line height.
struct DotTypeTests {
    @Test func theScaleRisesAndEveryLineClearsItsSize() {
        let reading: [DotType] = [.micro, .caption, .label, .footnote, .body, .headline, .title, .largeTitle]
        for (smaller, larger) in zip(reading, reading.dropFirst()) {
            #expect(smaller.points.size < larger.points.size, "\(smaller) is not smaller than \(larger)")
            #expect(smaller.points.lineHeight <= larger.points.lineHeight, "\(smaller) leads more than \(larger)")
        }
        for role in DotType.allCases {
            #expect(role.points.lineHeight > role.points.size, "\(role) has no room to breathe")
        }
    }

    @Test func codeAndMetadataAreMonospacedAndTheRestIsNot() {
        for role in DotType.allCases {
            let mono: Bool = role == .code || role == .meta
            #expect((role.design == .monospaced) == mono, "\(role)")
        }
    }

    @Test func titlesCarryTheWeight() {
        #expect(DotType.body.weight == .regular)
        #expect(DotType.headline.weight == .semibold)
        #expect(DotType.title.weight == .semibold)
        #expect(DotType.largeTitle.weight == .bold)
    }

    /// At twice the size the line height doubles too: the spacing is what the doubled line height leaves over the
    /// font's natural one, and a font already taller than the role asks for gets no spacing rather than a negative.
    @Test func lineSpacingScalesWithTheSize() {
        let body = DotType.body
        #expect(body.lineSpacing(scaledSize: body.points.size, naturalLineHeight: 20) == 3)
        #expect(body.lineSpacing(scaledSize: body.points.size * 2, naturalLineHeight: 40) == 6)
        #expect(body.lineSpacing(scaledSize: body.points.size, naturalLineHeight: 30) == 0)
    }
}
