import Foundation

/// The app and phone a problem report came from (item 3138).
public struct ReportApp: Encodable, Equatable, Sendable {
    public let version: String
    public let build: String
    public let system: String
    public let model: String

    public init(version: String, build: String, system: String, model: String) {
        self.version = version
        self.build = build
        self.system = system
        self.model = model
    }
}

/// `POST /api/reports`: the owner's words, the screen it happened on, the app, and the pictures uploaded before it
/// (`POST /api/attachments`), in order.
public struct ProblemReportRequest: Encodable, Equatable, Sendable {
    public let text: String
    public let screen: String
    public let app: ReportApp
    public let attachmentIds: [String]

    public init(text: String, screen: String, app: ReportApp, attachmentIds: [String]) {
        self.text = text
        self.screen = screen
        self.app = app
        self.attachmentIds = attachmentIds
    }

    private enum CodingKeys: String, CodingKey {
        case text, screen, app
        case attachmentIds = "attachment_ids"
    }
}

/// The kept report: its id, which the owner can name to the team, and how many pictures it holds.
public struct ProblemReportView: Decodable, Equatable, Sendable {
    public let id: String
    public let pictures: Int
}

/// At most this many pictures go with one report (the engine's `MAX_REPORT_PICTURES`).
public let maxReportPictures: Int = 5

extension DaemonAPI {
    /// Uploads the pictures one by one, then keeps the report on the Mac (item 3138). A picture that fails to upload
    /// fails the whole report: nothing is kept without the screens the owner chose.
    public func sendReport(text: String, screen: String, app: ReportApp, jpegs: [Data]) async throws(DaemonRequestError) -> ProblemReportView {
        var ids: [String] = []
        for (index, jpeg) in jpegs.prefix(maxReportPictures).enumerated() {
            ids.append(try await uploadAttachment(name: "report-\(index + 1).jpg", jpeg: jpeg))
        }
        let request: ProblemReportRequest = ProblemReportRequest(text: text, screen: screen, app: app, attachmentIds: ids)
        return try await send("POST", "/api/reports", body: Self.json(request))
    }
}
