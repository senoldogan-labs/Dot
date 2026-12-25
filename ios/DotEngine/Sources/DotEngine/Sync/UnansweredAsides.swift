import Foundation

// A side question (`/btw`) that got no answer comes back to the composer of its chat (item 4176). It waits in the app's
// model until a screen of the chat takes it, as the screen that asked may have been left meanwhile.

/// A side question that got no answer: the words as they were typed, and why, in the app's words.
public struct UnansweredAside: Equatable, Sendable {
    public let asked: String
    public let why: String

    public init(asked: String, why: String) {
        self.asked = asked
        self.why = why
    }
}

/// The composer's words: what its box holds and the edit of a queued message open over it.
public struct ComposerWords: Equatable, Sendable {
    public let box: String
    public let edit: QueueEdit?

    public init(box: String, edit: QueueEdit?) {
        self.box = box
        self.edit = edit
    }

    /// What the chat's kept draft holds: under an edit, the words the box held before it.
    public var draft: String { edit?.liveDraft ?? box }

    /// Opening a different queued row replaces the edit, not a refused send already kept under it.
    public func beginningEdit(of message: QueuedMessageView) -> QueueEdit {
        var next = QueueEdit(message: message, liveDraft: box)
        if let edit, edit.holdsRefusedWords {
            next.liveDraft = edit.liveDraft
            next.holdsRefusedWords = true
        }
        return next
    }
}

/// The composer's words once the side questions `unanswered`, oldest first, are back in them: in the box, and under an
/// open edit also in what Cancel or ✓ put back. Pure.
public func composerTaking(_ unanswered: [UnansweredAside], box: String, edit: QueueEdit?) -> ComposerWords {
    let asked: [String] = unanswered.map(\.asked)
    let edited: QueueEdit? = edit.map { open in
        var next: QueueEdit = open
        next.liveDraft = words(open.liveDraft, taking: asked)
        return next
    }
    return ComposerWords(box: words(box, taking: asked), edit: edited)
}

/// A refused send comes back after the owner's newer words, not into the message being edited. The caller keeps
/// `draft` before letting the outbox entry go. An attachment-only send brings no new words.
public func composerTaking(refused: String, box: String, edit: QueueEdit?) -> ComposerWords {
    guard !refused.isEmpty else { return ComposerWords(box: box, edit: edit) }
    func adding(to held: String) -> String { held.isEmpty ? refused : held + "\n" + refused }
    var next = edit
    if let open = edit {
        next?.liveDraft = adding(to: open.liveDraft)
        next?.holdsRefusedWords = true
    }
    return ComposerWords(box: adding(to: box), edit: next)
}

/// `held` with the questions `asked` in it, in their order. Behind a side question that stands there already, else ahead
/// of what was typed: either way the whole begins with its command, so that sent as it stands it is asked on the side
/// again and never goes into the run. Pure.
private func words(_ held: String, taking asked: [String]) -> String {
    let questions: String = asked.joined(separator: "\n\n")
    if asked.isEmpty { return held }
    if held.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return questions }
    if case .aside = composerCommand(held) { return held + "\n\n" + questions }
    return questions + "\n\n" + held
}

/// The box once the queued message being edited turned out to have started: the edited `words` stay as a new message,
/// behind what stood in the box before the edit when that is a side question, which would be lost otherwise. Pure.
public func boxOfGoneEdit(_ words: String, liveDraft: String) -> String {
    guard case .aside = composerCommand(liveDraft) else { return words }
    return liveDraft + "\n\n" + words
}
