import CryptoKit
import Foundation
import Observation

/// The Turkish voices Dot brings itself (item 4311). They are made on this iPhone: nothing that is said leaves it, and no
/// network is needed once a voice is here. The iPhone's own voices stay in the list beside them.
enum OwnVoice: String, CaseIterable, Identifiable, Sendable {
    case ela = "female_2"
    case defne = "female_1"
    case lale = "female_3"
    case mert = "male_2"
    case kaan = "male_3"
    /// A network of its own.
    case ema

    /// What the owner's choice is kept as, beside the identifiers of the iPhone's voices.
    var id: String { "dot.\(rawValue)" }

    init?(id: String?) {
        guard let id, id.hasPrefix("dot."), let voice = Self(rawValue: String(id.dropFirst(4))) else { return nil }
        self = voice
    }

    var name: String {
        switch self {
        case .ela: "Ela"
        case .defne: "Defne"
        case .lale: "Lale"
        case .mert: "Mert"
        case .kaan: "Kaan"
        case .ema: "Ema"
        }
    }

    var character: String {
        switch self {
        case .ela: String(localized: "Warm and friendly", comment: "Voice settings: how one of Dot's Turkish voices sounds")
        case .defne: String(localized: "Bright and lively", comment: "Voice settings: how one of Dot's Turkish voices sounds")
        case .lale: String(localized: "Confident and clear", comment: "Voice settings: how one of Dot's Turkish voices sounds")
        case .mert: String(localized: "Young and lively", comment: "Voice settings: how one of Dot's Turkish voices sounds")
        case .kaan: String(localized: "Deep and firm", comment: "Voice settings: how one of Dot's Turkish voices sounds")
        case .ema: String(localized: "Natural and flowing", comment: "Voice settings: how one of Dot's Turkish voices sounds")
        }
    }

    /// What this voice needs on the phone. Five of them share one network.
    var files: [VoiceFile] {
        switch self {
        case .ema: [.ema]
        default: [.model, .pieces] + [VoiceFile.memory(self)].compactMap(\.self)
        }
    }
}

/// One file of the voices, as it lies in Dot's release on GitHub: its place in the voices' folder, its size and what its
/// contents must come to. `voice/voices.sh` makes them and prints the list in `OwnVoiceFiles.swift`.
struct VoiceFile: Hashable, Sendable {
    let path: String
    let bytes: Int
    let sha256: String

    var url: URL { Self.release.appending(path: (path as NSString).lastPathComponent) }

    private static let release: URL = URL(string: "https://github.com/senoldogan-labs/Dot/releases/download/turkish-voices-1")!
}

/// The voices' files on this iPhone, and the download that brings them.
@MainActor
@Observable
final class OwnVoiceStore {
    static let shared: OwnVoiceStore = OwnVoiceStore()

    enum Failure: Error { case answered(Int), damaged(String) }

    /// Kept out of the phone's backup: they can be brought again.
    nonisolated static let folder: URL = .applicationSupportDirectory.appending(path: "Voices")

    /// How much of the voice being brought is here, 0 to 1; `nil` while none is.
    private(set) var progress: Double?
    private(set) var bringing: OwnVoice?
    /// Why the voices could not be brought, or taken off, the last time; `nil` once the next try begins.
    private(set) var failure: String?
    private(set) var here: Set<OwnVoice> = OwnVoiceStore.found()
    @ObservationIgnored private var work: Task<Void, Never>?

    nonisolated static func found() -> Set<OwnVoice> {
        Set(OwnVoice.allCases.filter { voice in voice.files.allSatisfy(isHere) })
    }

    nonisolated private static func isHere(_ file: VoiceFile) -> Bool {
        let place: URL = folder.appending(path: file.path)
        return (try? place.resourceValues(forKeys: [.fileSizeKey]).fileSize) == file.bytes
    }

    /// The bytes still to come for `voice`.
    func missing(_ voice: OwnVoice) -> Int { voice.files.filter { !Self.isHere($0) }.map(\.bytes).reduce(0, +) }

    /// Brings `voice`, then does `then`; a tap on another voice meanwhile brings that one instead.
    func bring(_ voice: OwnVoice, then: @escaping @MainActor () -> Void) {
        work?.cancel()
        failure = nil
        (bringing, progress) = (voice, 0)
        work = Task {
            do {
                try await self.download(voice)
                try Task.checkCancellation()
                self.here = Self.found()
                (self.bringing, self.progress) = (nil, nil)
                then()
            } catch {
                guard !Task.isCancelled else { return }
                self.failure = Self.words(error)
                (self.bringing, self.progress) = (nil, nil)
            }
        }
    }

    func cancel() {
        work?.cancel()
        (bringing, progress) = (nil, nil)
    }

    /// The bytes the voices take on this iPhone, those of a voice whose download was stopped half way too.
    var bytesHere: Int { Set(OwnVoice.allCases.flatMap(\.files)).filter(Self.isHere).map(\.bytes).reduce(0, +) }

    /// Takes every voice off this iPhone.
    func remove() {
        cancel()
        failure = nil
        do {
            try FileManager.default.removeItem(at: Self.folder)
        } catch {
            failure = String(localized: "The voices could not be deleted: \(error.localizedDescription)", comment: "Voice settings: deleting the downloaded voices failed; the argument is the system's reason")
        }
        here = Self.found()
    }

    private func download(_ voice: OwnVoice) async throws {
        let missing: [VoiceFile] = voice.files.filter { !Self.isHere($0) }
        let whole: Double = Double(max(1, missing.map(\.bytes).reduce(0, +)))
        var done: Int = 0
        for file in missing {
            let before: Int = done
            try await Self.fetch(file) { bytes in
                Task { @MainActor in
                    guard self.bringing == voice else { return }
                    self.progress = min(1, Double(before + bytes) / whole)
                }
            }
            done += file.bytes
        }
    }

    /// One file into its place, only when its contents are the ones Dot published.
    nonisolated private static func fetch(_ file: VoiceFile, told: @escaping @Sendable (Int) -> Void) async throws {
        let watcher: DownloadWatcher = DownloadWatcher(told: told)
        let (temporary, response): (URL, URLResponse) = try await URLSession.shared.download(from: file.url, delegate: watcher)
        defer { try? FileManager.default.removeItem(at: temporary) }
        if let status = (response as? HTTPURLResponse)?.statusCode, status != 200 { throw Failure.answered(status) }
        guard try digest(temporary) == file.sha256 else { throw Failure.damaged(file.path) }
        var place: URL = folder.appending(path: file.path)
        try FileManager.default.createDirectory(at: place.deletingLastPathComponent(), withIntermediateDirectories: true)
        if FileManager.default.fileExists(atPath: place.path) { try FileManager.default.removeItem(at: place) }
        try FileManager.default.moveItem(at: temporary, to: place)
        var kept: URLResourceValues = URLResourceValues()
        kept.isExcludedFromBackup = true
        try place.setResourceValues(kept)
    }

    nonisolated static func digest(_ file: URL) throws -> String {
        let handle: FileHandle = try FileHandle(forReadingFrom: file)
        defer { try? handle.close() }
        var hash: SHA256 = SHA256()
        while let part = try handle.read(upToCount: 1 << 20), !part.isEmpty { hash.update(data: part) }
        return hash.finalize().map { String(format: "%02x", $0) }.joined()
    }

    private static func words(_ error: any Error) -> String {
        switch error {
        case Failure.answered(let status):
            String(localized: "The voice could not be downloaded: the server answered \(status). Try again in a while.", comment: "Voice settings: a download failed; the argument is an HTTP status")
        case Failure.damaged:
            String(localized: "The voice arrived damaged and was not kept. Try again.", comment: "Voice settings: a downloaded voice did not match what was published")
        default:
            String(localized: "The voice could not be downloaded: \(error.localizedDescription)", comment: "Voice settings: a download failed; the argument is the system's reason")
        }
    }
}

/// Tells how far a download is.
private final class DownloadWatcher: NSObject, URLSessionTaskDelegate, Sendable {
    private let told: @Sendable (Int) -> Void

    init(told: @escaping @Sendable (Int) -> Void) { self.told = told }

    func urlSession(_ session: URLSession, didCreateTask task: URLSessionTask) {
        // Looked at twice a second until the task is over.
        Task { [told] in
            while task.state != .completed, task.state != .canceling {
                try? await Task.sleep(for: .milliseconds(500))
                told(Int(task.countOfBytesReceived))
            }
        }
    }
}
