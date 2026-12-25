// The phone's keyboard writes into a hidden field, and the other computer's caret stands at the end of what was sent of
// it (item 4123): what makes it hold the field's words is so many Backspaces and then a text. To a computer that takes
// one as a whole, that is one `correct` event, which it types only where the words went (item 4175).

/// Backspaces first, then `text`.
public struct FieldChange: Equatable, Sendable {
    public let erased: Int
    public let text: String

    public init(erased: Int, text: String) {
        self.erased = erased
        self.text = text
    }

    public var isEmpty: Bool { erased == 0 && text.isEmpty }
}

/// What of the hidden field reached the other computer.
public struct SentField: Equatable, Sendable {
    public let sent: String

    public init(sent: String) {
        self.sent = sent
    }

    /// From what was sent to what `field` holds now, counted in characters, as one Backspace erases one. A line break is
    /// a space, as only the Return key presses Return; the mark iOS sets where dictated words are still to come is none.
    public func change(to field: String) -> (change: FieldChange, after: SentField) {
        let wanted: String = String(field.compactMap { character -> Character? in
            if character == "\u{FFFC}" { return nil }
            return character.isNewline ? " " : character
        })
        let kept: Int = zip(sent, wanted).prefix { $0 == $1 }.count
        return (FieldChange(erased: sent.count - kept, text: String(wanted.dropFirst(kept))), SentField(sent: wanted))
    }
}

/// `change` in the events a Mac from before item 4175 takes, its Backspaces and its text with no modifier down.
public func macChangeEvents(_ change: FieldChange) -> [MacControlEvent] {
    Array(repeating: MacControlEvent.key(macChord(RowKey.delete.rawValue, modifiers: [])), count: change.erased) + macTextEvents(change.text)
}

/// `change` in the events a page takes from a Mac from before item 4175, its Backspaces and its text with no modifier
/// down.
public func pageChangeEvents(_ change: FieldChange) -> [RemoteInputEvent] {
    Array(repeating: RemoteInputEvent.key(RowKey.delete.pageName), count: change.erased) + textEvents(change.text)
}

/// `change` in the events of a Mac that takes corrections. One that takes nothing back is typing. A text too long for
/// one event goes on in further corrections, not in plain text, so that none of it lands where the start was refused.
public func macCorrectionEvents(_ change: FieldChange) -> [MacControlEvent] {
    guard change.erased > 0 else { return macTextEvents(change.text) }
    return correctionParts(change).map { MacControlEvent.correct(erased: $0.erased, text: $0.text) }
}

/// `change` in the events of a page of a Mac that takes corrections, as `macCorrectionEvents`.
public func pageCorrectionEvents(_ change: FieldChange) -> [RemoteInputEvent] {
    guard change.erased > 0 else { return textEvents(change.text) }
    return correctionParts(change).map { RemoteInputEvent.correct(erased: $0.erased, text: $0.text) }
}

/// The first part erases; those after it only go on writing.
private func correctionParts(_ change: FieldChange) -> [FieldChange] {
    let pieces: [String] = textPieces(change.text)
    return [FieldChange(erased: change.erased, text: pieces.first ?? "")] + pieces.dropFirst().map { FieldChange(erased: 0, text: $0) }
}
