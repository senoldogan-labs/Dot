import Foundation
import SwiftUI
import Testing
@testable import DotLook

/// The owner's scale as data: every role's text style, weight, design, tracking, uppercasing and colour role, held
/// to the table in `roadmap/3066.md`, and the uppercasing held to the locale it is given.
struct DotTypeTests {
    /// The table, one row per role. `screenTitle` is the platform's own row, added below.
    private var table: [(role: DotType, style: DotType.Style)] {
        var rows: [(role: DotType, style: DotType.Style)] = [
            (.profileName, DotType.Style(textStyle: .title2, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)),
            (.profileHeaderName, DotType.Style(textStyle: .title3, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)),
            (.sheetTitle, DotType.Style(textStyle: .headline, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)),
            (.rowTitle, DotType.Style(textStyle: .headline, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)),
            (.body, DotType.Style(textStyle: .body, weight: .regular, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)),
            (.rowSubtitle, DotType.Style(textStyle: .subheadline, weight: .regular, design: .default, tracking: 0, isUppercase: false, colourRole: .secondary)),
            (.caption, DotType.Style(textStyle: .footnote, weight: .regular, design: .default, tracking: 0, isUppercase: false, colourRole: .secondary)),
            (.sectionHeader, DotType.Style(textStyle: .footnote, weight: .medium, design: .default, tracking: 0.5, isUppercase: true, colourRole: .secondary)),
            (.cardTitle, DotType.Style(textStyle: .title2, weight: .bold, design: .default, tracking: 0, isUppercase: true, colourRole: .card)),
            (.cardMeta, DotType.Style(textStyle: .caption, weight: .regular, design: .monospaced, tracking: 1.5, isUppercase: true, colourRole: .card)),
            (.code, DotType.Style(textStyle: .subheadline, weight: .regular, design: .monospaced, tracking: 0, isUppercase: false, colourRole: .primary)),
            (.namePill, DotType.Style(textStyle: .subheadline, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)),
        ]
        #if os(macOS)
        rows.append((.screenTitle, DotType.Style(textStyle: .largeTitle, weight: .bold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)))
        #else
        rows.append((.screenTitle, DotType.Style(textStyle: .title, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)))
        #endif
        return rows
    }

    @Test func everyRoleMatchesTheOwnersScale() {
        #expect(Set(table.map { $0.role }) == Set(DotType.allCases), "the table must name every role exactly once")
        #expect(table.count == DotType.allCases.count)
        for (role, expected) in table {
            #expect(role.style.textStyle == expected.textStyle, "\(role) text style")
            #expect(role.style.weight == expected.weight, "\(role) weight")
            #expect(role.style.design == expected.design, "\(role) design")
            #expect(role.style.tracking == expected.tracking, "\(role) tracking")
            #expect(role.style.isUppercase == expected.isUppercase, "\(role) uppercasing")
            #expect(role.style.colourRole == expected.colourRole, "\(role) colour role")
        }
    }

    /// Uppercase roles case their words in the locale they are given: Turkish dotted capital I under a Turkish
    /// locale, plain I under an English one. A role that does not uppercase leaves its words alone in either.
    @Test func uppercasingFollowsTheLocale() {
        let turkish = Locale(identifier: "tr_TR")
        let english = Locale(identifier: "en_US")
        #expect(DotType.sectionHeader.cased("i", locale: turkish) == "İ")
        #expect(DotType.cardTitle.cased("istanbul", locale: turkish) == "İSTANBUL")
        #expect(DotType.cardMeta.cased("i", locale: english) == "I")
        #expect(DotType.body.cased("i", locale: turkish) == "i")
        #expect(DotType.code.cased("let i = 1", locale: turkish) == "let i = 1")
    }
}
