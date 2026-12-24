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
/// chat does not show already (`shown`, by file name). A file named by its path and by its name alone is one card (pure).
public func mediaCards(_ names: [String], files: FileChips, shown: [String], most: Int) -> [MediaCardName] {
    let paths: [String] = names.filter { $0.contains("/") && files.draws($0) }
    let elsewhere: Set<String> = Set(shown.map { ($0 as NSString).lastPathComponent })
    var taken: Set<String> = []
    var cards: [MediaCardName] = []
    for name in names where files.draws(name) && cards.count < most {
        guard let kind: MediaCardKind = mediaCardKind(name) else { continue }
        let whole: String = name.contains("/") ? name : paths.first { ($0 as NSString).lastPathComponent == name } ?? name
        guard !elsewhere.contains((whole as NSString).lastPathComponent), taken.insert(whole).inserted else { continue }
        cards.append(MediaCardName(name: whole, kind: kind))
    }
    return cards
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
