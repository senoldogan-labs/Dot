import XCTest

@testable import DotEngine

/// The order and the choice of what shows of This chat's sections (item 2174).
final class SectionOrderTests: XCTestCase {
    private let defaults: [SectionDefault] = [
        SectionDefault(id: "run", shownAtFirst: true),
        SectionDefault(id: "recap", shownAtFirst: true),
        SectionDefault(id: "helpers", shownAtFirst: true),
        SectionDefault(id: "background", shownAtFirst: false),
    ]

    private func ids(_ choices: [SectionChoice]) -> [String] { choices.map(\.id) }

    func testAViewerWhoChoseNothingSeesTheAppsOrder() {
        XCTAssertEqual(arrangeSections(defaults, saved: nil), defaultChoices(defaults))
        XCTAssertEqual(defaultChoices(defaults).last, SectionChoice(id: "background", shown: false))
    }

    func testAKeptChoiceIsReadBackAndWhatIsNotOneIsNone() {
        let choices: [SectionChoice] = [SectionChoice(id: "recap", shown: false)]
        XCTAssertEqual(parseChoices(encodeChoices(choices)), choices)
        XCTAssertNil(parseChoices(""))
        XCTAssertNil(parseChoices("not json"))
        XCTAssertNil(parseChoices(#"[{"id":"recap","shown":"no"}]"#))
    }

    func testTheViewersOrderHoldsANewSectionComesAfterTheOneBeforeItAndAGoneOneGoes() {
        let saved: [SectionChoice] = [
            SectionChoice(id: "helpers", shown: true), SectionChoice(id: "gone", shown: true), SectionChoice(id: "run", shown: false),
        ]
        let arranged: [SectionChoice] = arrangeSections(defaults, saved: saved)
        XCTAssertEqual(ids(arranged), ["helpers", "background", "run", "recap"])
        XCTAssertEqual(arranged[2], SectionChoice(id: "run", shown: false))
        XCTAssertEqual(ids(arrangeSections(defaults, saved: [SectionChoice(id: "recap", shown: true)])), ["run", "recap", "helpers", "background"])
    }

    func testASectionIsShownOrHiddenAloneAndMovedAsAListMovesARow() {
        let choices: [SectionChoice] = defaultChoices(defaults)
        XCTAssertEqual(withShown(choices, id: "recap", shown: false)[1], SectionChoice(id: "recap", shown: false))
        XCTAssertEqual(withShown(choices, id: "recap", shown: false)[0], choices[0])
        XCTAssertEqual(ids(withMoved(choices, from: IndexSet(integer: 2), to: 0)), ["helpers", "run", "recap", "background"])
        XCTAssertEqual(ids(withMoved(choices, from: IndexSet(integer: 0), to: 4)), ["recap", "helpers", "background", "run"])
        XCTAssertEqual(ids(withMoved(choices, from: IndexSet(integer: 0), to: 2)), ["recap", "run", "helpers", "background"])
    }

    func testASectionTheListLeftOutKeepsItsPlaceAndItsChoice() {
        let all: [SectionChoice] = withShown(defaultChoices(defaults), id: "helpers", shown: false)
        let shown: [SectionChoice] = all.filter { $0.id != "helpers" }
        let moved: [SectionChoice] = withMoved(shown, from: IndexSet(integer: 0), to: 3)
        XCTAssertEqual(withLeftOut(moved, all: all), [
            SectionChoice(id: "recap", shown: true), SectionChoice(id: "background", shown: false),
            SectionChoice(id: "helpers", shown: false), SectionChoice(id: "run", shown: true),
        ])
        XCTAssertEqual(withLeftOut(defaultChoices(defaults), all: all), defaultChoices(defaults), "a reset holds every section")
    }
}
