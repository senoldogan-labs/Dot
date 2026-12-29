import Foundation

/// A file the owner selected for a message. The name and media type travel with the content, even when sent later.
public struct OutgoingAttachment: Codable, Sendable, Equatable {
    /// A photo or a document, held in memory here and sent as the raw body of the streamed upload (`agent/attachments.py`).
    public static let maximumBytes: Int = 20 * 1024 * 1024
    /// A video or a sound, sent as the raw body of the streamed upload and written to disk as it arrives (item 1933).
    public static let maximumMediaBytes: Int = 200 * 1024 * 1024
    public static let maximumCount: Int = 10

    public enum Content: Codable, Sendable, Equatable {
        /// Held in memory (a photo, a document).
        case bytes(Data)
        /// A file of the app's own, uploaded as it is.
        case file(URL)
        /// A file in the outbox's folder, by its name there: the folder's address changes when the app is updated.
        case kept(String)
    }

    public let name: String
    public let mediaType: String
    public let content: Content
    public let byteCount: Int

    public init(name: String, mediaType: String, data: Data) {
        self.name = name
        self.mediaType = mediaType
        self.content = .bytes(data)
        self.byteCount = data.count
    }

    public init(name: String, mediaType: String, file: URL, byteCount: Int) {
        self.name = name
        self.mediaType = mediaType
        self.content = .file(file)
        self.byteCount = byteCount
    }

    /// A secret added to the message (item 4421). Its value went to the Mac as it was typed and is nowhere on the phone:
    /// what travels here is the id the Mac gave for it, so the draft and the outbox keep it as they keep a file.
    public init(secret name: String, id: String) {
        self.init(name: name, mediaType: Self.secretType, data: Data(id.utf8))
    }

    /// The Mac's id of a secret, or `nil` for a file.
    public var secretId: String? {
        guard mediaType == Self.secretType, case .bytes(let id) = content else { return nil }
        return String(decoding: id, as: UTF8.self)
    }

    /// The size the Mac tells of an attachment of this type and byte count: a secret has none there, as what is counted
    /// here is its id.
    public static func sizeOnMac(mediaType: String, byteCount: Int) -> Int { mediaType == secretType ? 0 : byteCount }

    private static let secretType: String = "application/x-dot-secret"

    /// The same attachment kept in the outbox's folder as ``fileName``.
    func kept(as fileName: String) -> OutgoingAttachment {
        OutgoingAttachment(name: name, mediaType: mediaType, kept: fileName, byteCount: byteCount)
    }

    private init(name: String, mediaType: String, kept fileName: String, byteCount: Int) {
        self.name = name
        self.mediaType = mediaType
        self.content = .kept(fileName)
        self.byteCount = byteCount
    }
}

/// Progress of the current request within a message's batch of attachments.
public struct AttachmentUploadProgress: Sendable, Equatable {
    public let number: Int
    public let count: Int
    public let percent: Int
}
