import Foundation

// What "Saved passwords" (item 3881) reads from Dot's vault on this Mac. A record holds no secret.

/// One item of `GET /api/vault/items`: only the logins of them are listed here.
public struct VaultRecord: Decodable, Equatable, Sendable, Identifiable {
    public let id: String
    public let kind: String
    public let label: String
    public let website: String?
    public let username: String?

    public init(id: String, kind: String, label: String, website: String?, username: String?) {
        self.id = id
        self.kind = kind
        self.label = label
        self.website = website
        self.username = username
    }
}

public struct VaultList: Decodable, Equatable, Sendable {
    public let items: [VaultRecord]
}

/// The logins whose site, name or account holds what was typed.
public func logins(_ records: [VaultRecord], matching search: String) -> [VaultRecord] {
    records.filter { record in
        record.kind == "login" && found(search, in: [record.label, record.website ?? "", record.username ?? ""])
    }
}

/// Rows of a file that were left out, and the engine's reason.
public struct SkippedRows: Decodable, Equatable, Sendable {
    public let reason: String
    public let count: Int
}

/// What `POST /api/vault/items/import` did.
public struct ImportReport: Decodable, Equatable, Sendable {
    public let format: String
    public let rows: Int
    public let imported: Int
    public let skipped: [SkippedRows]
    public let notesLeftOut: Int
    public let stopped: String?
    public let updated: Int
    public let updatedLogins: [String]

    enum CodingKeys: String, CodingKey {
        case format, rows, imported, skipped, stopped, updated
        case notesLeftOut = "notes_left_out"
        case updatedLogins = "updated_logins"
    }
}

/// The report in the owner's words, a line for each thing that happened.
public func importLines(_ report: ImportReport, words: PasswordWords) -> [String] {
    var lines: [String] = [
        words.taken.replacingOccurrences(of: "%1$@", with: String(report.imported))
            .replacingOccurrences(of: "%2$@", with: report.format)
    ]
    if report.updated > 0 {
        lines.append(
            words.updated.replacingOccurrences(of: "%1$@", with: String(report.updated))
                .replacingOccurrences(of: "%2$@", with: report.updatedLogins.joined(separator: ", "))
        )
    }
    if !report.skipped.isEmpty {
        let reasons: String = report.skipped.map { "\($0.reason) (\($0.count))" }.joined(separator: ", ")
        lines.append(
            words.leftOut.replacingOccurrences(of: "%1$@", with: String(report.skipped.reduce(0) { $0 + $1.count }))
                .replacingOccurrences(of: "%2$@", with: String(report.rows))
                .replacingOccurrences(of: "%3$@", with: reasons)
        )
    }
    if report.notesLeftOut > 0 {
        lines.append(words.notesLeftOut.replacingOccurrences(of: "%@", with: String(report.notesLeftOut)))
    }
    if let stopped: String = report.stopped {
        lines.append(words.stopped.replacingOccurrences(of: "%@", with: stopped))
    }
    return lines
}
