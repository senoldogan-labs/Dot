import Foundation

/// The phone's list row density (item 3554): the web's `dot.density` choices, stored with its raw values. The phone
/// keeps the choice in `PrefKey.rowDensity`; it never goes to the Mac.
public enum ListDensity: String, Sendable, CaseIterable {
    /// Room around every row (the default: the phone's rows before the choice).
    case comfortable
    /// Rows sit closer, for more on one screen.
    case compact

    /// The choice kept under `raw`, `comfortable` when none is.
    public static func chosen(_ raw: String) -> ListDensity { ListDensity(rawValue: raw) ?? .comfortable }
}

/// The row pitches a density draws, in points (item 3554). Every height stays at or above the 44 pt hit floor, so a
/// finger keeps its room in both choices.
public struct ListRowMetrics: Sendable, Equatable {
    /// The phone's 44 pt hit floor: no row, or its tap target, goes under it.
    public static let hit: Double = 44
    /// The air above and below a row's words.
    public let rowPadding: Double
    /// A row of one line.
    public let rowMinHeight: Double
    /// A row with a description under its title.
    public let describedMinHeight: Double
    /// A row of the home: the 44 pt face with air above and below.
    public let homePitch: Double
}

/// The row pitches `density` draws (item 3554): `comfortable` is the phone's rows as they stand, `compact` sits them
/// closer in the vertical only. Pure. Every height is held at or above the 44 pt hit floor.
public func listRowMetrics(_ density: ListDensity) -> ListRowMetrics {
    let pitches: (padding: Double, row: Double, described: Double, home: Double)
    switch density {
    case .comfortable: pitches = (10.5, 49, 63, 72)
    case .compact: pitches = (7, 44, 56, 64)
    }
    return ListRowMetrics(
        rowPadding: pitches.padding,
        rowMinHeight: max(ListRowMetrics.hit, pitches.row),
        describedMinHeight: max(ListRowMetrics.hit, pitches.described),
        homePitch: max(ListRowMetrics.hit, pitches.home))
}
