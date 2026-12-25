import Foundation

// What VoiceOver must be told of a row or a control because the screen only draws it (item 4204). Pure.

/// A mark a chat's row draws beside its name.
public enum RowMark: Sendable, Equatable {
    case pinned
    case muted
}

/// The marks a chat's row says, in the order it draws them.
public func rowMarks(pinned: Bool, muted: Bool) -> [RowMark] {
    (pinned ? [.pinned] : []) + (muted ? [.muted] : [])
}

/// Which picture one is among those shown together, counted from one.
public struct PhotoPlace: Sendable, Equatable {
    public let number: Int
    public let count: Int

    public init(number: Int, count: Int) {
        self.number = number
        self.count = count
    }
}

/// The place of the picture `id` among `ids`, which tells two files of one name apart; `nil` for a picture alone, or one
/// that is not among them.
public func photoPlace(of id: String, in ids: [String]) -> PhotoPlace? {
    guard ids.count > 1, let at: Int = ids.firstIndex(of: id) else { return nil }
    return PhotoPlace(number: at + 1, count: ids.count)
}

/// `words` with the name of what they act on, when it is not the chat itself: two rows or buttons alike in every word
/// but their task's are told apart.
public func namingTarget(_ words: String, _ target: String?) -> String {
    [words, target].compactMap { $0 }.joined(separator: ", ")
}
