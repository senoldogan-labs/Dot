import DotEngine
import Foundation
import UniformTypeIdentifiers

enum AttachmentError: LocalizedError {
    case tooMany
    case invalid(String)
    case tooLarge(String, Int)

    var errorDescription: String? {
        switch self {
        case .tooMany: "Choose up to \(OutgoingAttachment.maximumCount) files."
        case .invalid(let name): "Choose a regular file. \(name) cannot be attached."
        case .tooLarge(let name, let limit): "\(name) exceeds the \(limit / 1024 / 1024) MB limit."
        }
    }
}

/// Keep only URLs in drafts. Read documents off the main actor and let the outbox copy
/// and stream media without holding the entire movie or sound in memory.
@concurrent func attachments(at urls: [URL]) async throws -> [OutgoingAttachment] {
    guard urls.count <= OutgoingAttachment.maximumCount else { throw AttachmentError.tooMany }
    return try urls.map { url in
        let name = url.lastPathComponent
        let info = try url.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey, .contentTypeKey])
        guard url.isFileURL, info.isRegularFile == true, let size = info.fileSize, let type = info.contentType,
              let media = type.preferredMIMEType else { throw AttachmentError.invalid(name) }
        let streaming = type.conforms(to: .audiovisualContent)
        let limit = streaming ? OutgoingAttachment.maximumMediaBytes : OutgoingAttachment.maximumBytes
        guard size <= limit else { throw AttachmentError.tooLarge(name, limit) }
        if streaming { return OutgoingAttachment(name: name, mediaType: media, file: url, byteCount: size) }
        return OutgoingAttachment(name: name, mediaType: media, data: try Data(contentsOf: url))
    }
}
