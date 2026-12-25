import DotEngine
import SwiftUI
import UIKit

// The phone's keyboard for a screen used by hand: the Mac, a held run's page and the sign-in window (item 4123).

/// What is typed, dictated or pasted on the phone's keyboard while a page or the Mac is held.
@MainActor
protocol KeyTaker: AnyObject {
    /// The field that has the keyboard for this taker, to be told when its words are not at the caret any more.
    var keys: KeyCatcherView? { get set }
    /// One typed key; a latched modifier goes with it.
    func type(_ key: String)
    /// A whole text (dictated, composed, pasted) or a correction of one, written as it is, with no modifier.
    func write(_ change: FieldChange)
    func enter()
    func backspace()
}

/// An invisible field that takes the phone's keyboard while `active`, and hands what comes of it to `taker`.
struct KeyCatcher: UIViewRepresentable {
    let active: Bool
    let taker: any KeyTaker

    func makeUIView(context: Context) -> KeyCatcherView {
        let view: KeyCatcherView = KeyCatcherView(stillness: KeyCatcherView.stillness)
        view.taker = taker
        return view
    }

    func updateUIView(_ view: KeyCatcherView, context: Context) {
        view.taker = taker
        if active, !view.isFirstResponder {
            view.becomeFirstResponder()
        } else if !active, view.isFirstResponder {
            view.resignFirstResponder()
        }
    }
}

/// A text view that nobody sees, so that iOS itself does dictation, input methods and paste (item 4123). A typed key goes
/// to `taker` at once. Any other change of the field waits until the field stands still or iOS says that dictation
/// ended, as dictation and input methods correct their words while one writes; what they correct after it was sent is
/// erased and written again.
final class KeyCatcherView: UITextView {
    /// Calls `act` once the field stood still; what it returns takes that back.
    typealias Stillness = @MainActor (_ act: @escaping @MainActor () -> Void) -> (@MainActor () -> Void)

    static let stillness: Stillness = { act in
        let wait: Task<Void, Never> = Task {
            do { try await Task.sleep(for: .milliseconds(700)) } catch { return }
            act()
        }
        return { wait.cancel() }
    }

    weak var taker: (any KeyTaker)? {
        didSet { taker?.keys = self }
    }
    private let stillness: Stillness
    private var stopWaiting: (@MainActor () -> Void)?
    private var sent: SentField = SentField(sent: "")
    /// Set while a typed key or an emptying changes the field, which is nothing to wait for.
    private var changing: Bool = false

    init(stillness: @escaping Stillness) {
        self.stillness = stillness
        super.init(frame: .zero, textContainer: nil)
        autocorrectionType = .no
        autocapitalizationType = .none
        spellCheckingType = .no
        smartQuotesType = .no
        smartDashesType = .no
        smartInsertDeleteType = .no
        inlinePredictionType = .no
        mathExpressionCompletionType = .no
        writingToolsBehavior = .none
        // The bar an iPad puts over its keyboard has undo, copy and paste of its own.
        inputAssistantItem.leadingBarButtonGroups = []
        inputAssistantItem.trailingBarButtonGroups = []
        backgroundColor = .clear
        tintColor = .clear
        isAccessibilityElement = false
        accessibilityElementsHidden = true
        NotificationCenter.default.addObserver(
            self, selector: #selector(stored), name: NSTextStorage.didProcessEditingNotification, object: textStorage)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { preconditionFailure("not made from a storyboard") }

    /// No finger lands on it: it has no caret to place, no loupe and no menu.
    override func point(inside point: CGPoint, with event: UIEvent?) -> Bool { false }
    /// No undo, copy or paste of the phone's on three fingers or a shake: they are on the picture of another computer.
    override var editingInteractionConfiguration: UIEditingInteractionConfiguration { .none }
    override var undoManager: UndoManager? { nil }
    /// Delete repeats on an empty field too: the other computer's field may hold more than this one.
    override var hasText: Bool { true }

    override func insertText(_ added: String) {
        let composing: Bool = markedTextRange != nil
        if !composing, added == "\n" {
            // Return: what still waits goes first, then the key, once (item 4176).
            settle()
            taker?.enter()
            forget()
        } else if !composing, !waits, added.count == 1 {
            moveCaretToEnd()
            changing = true
            super.insertText(added)
            changing = false
            let next: (change: FieldChange, after: SentField) = sent.change(to: text)
            sent = next.after
            // A mark typed onto the letter before it changes that one: the other computer gets the difference.
            if next.change == FieldChange(erased: 0, text: added) { taker?.type(added) } else { taker?.write(next.change) }
        } else {
            super.insertText(added)
            // A key goes out at once, with the words that still waited; a composed word goes once it is chosen.
            if (added.count == 1 && !composing) || (composing && markedTextRange == nil) { settle() }
        }
    }

    override func deleteBackward() {
        if markedTextRange != nil {
            super.deleteBackward()
        } else if text.isEmpty {
            settle()
            taker?.backspace()
        } else if waits {
            super.deleteBackward()
            settle()
        } else {
            moveCaretToEnd()
            changing = true
            super.deleteBackward()
            changing = false
            let next: (change: FieldChange, after: SentField) = sent.change(to: text)
            sent = next.after
            if next.change == FieldChange(erased: 1, text: "") { taker?.backspace() } else { taker?.write(next.change) }
        }
    }

    override func unmarkText() {
        super.unmarkText()
        settle()
    }

    /// UIKit's `UITextInput.dictationRecordingDidEnd()`, which `UITextView` does not implement, so there is no `super`.
    override func dictationRecordingDidEnd() { settle() }

    override func resignFirstResponder() -> Bool {
        let resigned: Bool = super.resignFirstResponder()
        if resigned { sendAndForget() }
        return resigned
    }

    /// Sends what waits, as the owner does something else on that computer next, and empties the field.
    func sendAndForget() {
        settle()
        forget()
    }

    /// Empties the field: its words are not at the other computer's caret any more, and what was not sent is dropped.
    func forget() {
        stopWaiting?()
        stopWaiting = nil
        changing = true
        if !text.isEmpty { text = "" }
        changing = false
        sent = SentField(sent: "")
    }

    /// Whether the field holds what the other computer does not.
    private var waits: Bool { !sent.change(to: text).change.isEmpty }

    private func settle() {
        guard !changing else { return }
        stopWaiting?()
        stopWaiting = nil
        let next: (change: FieldChange, after: SentField) = sent.change(to: text)
        guard !next.change.isEmpty else { return }
        sent = next.after
        taker?.write(next.change)
    }

    /// The field's characters changed, by whatever path iOS took.
    @objc private func stored() {
        guard !changing, textStorage.editedMask.contains(.editedCharacters) else { return }
        stopWaiting?()
        stopWaiting = stillness { [weak self] in
            // An input method's marked text waits for the owner's choice, however long it takes.
            guard let self, markedTextRange == nil else { return }
            settle()
        }
    }

    /// A typed key lands at the end, where the other computer's caret is.
    private func moveCaretToEnd() {
        let end: NSRange = NSRange(location: textStorage.length, length: 0)
        if selectedRange != end { selectedRange = end }
    }
}
