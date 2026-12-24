// Which of the files an answer names stand under it as a card (item 4057): a video or a picture the phone can show, each
// once. Drawing the cards is the app's.

import Foundation

public enum MediaCardKind: Sendable, Hashable {
    case video
    case picture
}

/// A file of an answer that stands under it as a card.
public struct MediaCardName: Sendable, Hashable, Identifiable {
    public let name: String
    public let kind: MediaCardKind
    public var id: String { name }

    public init(name: String, kind: MediaCardKind) {
        self.name = name
        self.kind = kind
    }
}

private let videoSuffixes: [String] = ["mp4", "mov", "m4v"]
private let pictureSuffixes: [String] = ["png", "jpg", "jpeg", "gif", "webp"]

/// The card a file of this name gets, by its suffix: `nil` for one that stays a name, mkv and webm among them, which iOS
/// does not play, and heic, which the Mac gives no picture of (pure).
public func mediaCardKind(_ name: String) -> MediaCardKind? {
    let suffix: String = (name as NSString).pathExtension.lowercased()
    if videoSuffixes.contains(suffix) { return .video }
    return pictureSuffixes.contains(suffix) ? .picture : nil
}

private let suffixBytes: [[UInt8]] = (videoSuffixes + pictureSuffixes).map { Array($0.utf8) }

/// Whether `words` may name a file that gets a card: a cheap look before they are read for names (pure). It goes over
/// the bytes once, since every answer of a chat is looked at whenever a message comes.
public func mayNameMedia(_ words: String) -> Bool {
    var words: String = words
    return words.withUTF8 { bytes in
        bytes.indices.contains { dot in
            bytes[dot] == UInt8(ascii: ".")
                && suffixBytes.contains { suffix in
                    dot + suffix.count < bytes.count && zip(suffix, bytes[(dot + 1)...]).allSatisfy { $0 == $1 | 0x20 || $0 == $1 }
                }
        }
    }
}

/// The cards under an answer that names `names`, in their order, at most `most`: those the Mac can show (`files`) and the
/// chat does not show already (`shown`). A file named in several ways (its whole path, its path from the home folder or
/// the workspace, its name alone) is one card, under the longest of them (pure).
public func mediaCards(_ names: [String], files: FileChips, shown: [String], most: Int) -> [MediaCardName] {
    let drawn: [String] = names.filter { files.draws($0) }
    var cards: [MediaCardName] = []
    for name in drawn where cards.count < most {
        guard let kind: MediaCardKind = mediaCardKind(name) else { continue }
        let whole: String = drawn.filter { mayBeOneFile($0, name) }.max { pathParts($0).count < pathParts($1).count } ?? name
        guard !(shown + cards.map(\.name)).contains(where: { mayBeOneFile($0, whole) }) else { continue }
        cards.append(MediaCardName(name: whole, kind: kind))
    }
    return cards
}

/// Whether two names may be one file (pure). The phone does not know the Mac's workspace, so a name with no place of its
/// own (`out/a.mp4`, `a.mp4`) may be any file whose path ends so. A whole path and one from the home folder say their
/// place: two of a kind are one file only when they are the same, and `~/work/a.mp4` is `/Users/me/work/a.mp4`.
func mayBeOneFile(_ one: String, _ other: String) -> Bool {
    let first: [Substring] = pathParts(one)
    let second: [Substring] = pathParts(other)
    switch (one.first, other.first) {
    case ("/", "/"), ("~", "~"): return first == second
    case ("/", "~"): return first.first == "Users" && first.count == second.count + 2 && ends(first, with: second)
    case ("~", "/"): return mayBeOneFile(other, one)
    case ("/", _), ("~", _): return ends(first, with: second)
    case (_, "/"), (_, "~"): return ends(second, with: first)
    default: return ends(first, with: second) || ends(second, with: first)
    }
}

private func ends(_ path: [Substring], with name: [Substring]) -> Bool {
    path.count >= name.count && path.suffix(name.count).elementsEqual(name)
}

private func pathParts(_ path: String) -> [Substring] {
    path.split(separator: "/").filter { $0 != "~" && $0 != "." }
}

/// The paths `generate_image` saved its pictures at, among `events`: the strip under the answer shows those pictures
/// already (item 2432), so they get no card (pure).
public func madePicturePaths(_ events: [EventRecord]) -> [String] {
    let done: Set<String> = Set(
        events.filter { $0.kind == "tool_result" && $0.data["tool"]?.string == generatedPictureTool && $0.data["ok"]?.bool == true }
            .compactMap { $0.data["call_id"]?.string })
    return events.compactMap { event in
        guard event.kind == "tool_call", let call: String = event.data["call_id"]?.string, done.contains(call) else { return nil }
        return event.data["args"]?["path"]?.string
    }
}
