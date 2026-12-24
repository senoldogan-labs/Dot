// A name in a chat's words is drawn as a file to tap only when the Mac can show it (item 4037): a chip is a promise, and
// an answer may name a file nothing has written yet. What the Mac said of a name, which names to ask about and which are
// drawn as files are decided here; the asking is the app's.

/// The most names one question to the Mac carries (`POST /api/files/openable`).
public let openableNamesPerAsk: Int = 50

/// What the Mac last said of one name of a chat's words.
public struct FileWord: Sendable, Hashable {
    /// Whether it can show the file.
    public let shows: Bool
    /// The chat's newest ended run when it was asked, `nil` when none had ended.
    public let after: String?

    public init(shows: Bool, after: String?) {
        self.shows = shows
        self.after = after
    }
}

/// Which of the names words hold are drawn as files.
public enum FileChips: Sendable, Hashable {
    /// Every name, where there is no chat to ask about.
    case every
    /// The names the Mac said it can show.
    case only(Set<String>)

    public func draws(_ path: String) -> Bool {
        switch self {
        case .every: true
        case .only(let shown): shown.contains(path)
        }
    }
}

/// The files of words that name `names`, given what the Mac `said` of them: a name not answered yet, or one it cannot
/// show, stands as the words it was written as (pure).
public func fileChips(_ names: [String], said: [String: FileWord]) -> FileChips {
    let shown: Set<String> = Set(names.filter { said[$0]?.shows == true })
    return shown.count == Set(names).count ? .every : .only(shown)
}

/// The names to ask the Mac about: those never answered, and those answered before the chat's newest ended run `after`,
/// which may have made or removed a file (pure).
public func namesToAsk(_ names: [String], said: [String: FileWord], after: String?) -> [String] {
    names.filter { name in
        guard let word: FileWord = said[name] else { return true }
        return word.after != after
    }
}
