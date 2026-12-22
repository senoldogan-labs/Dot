import Foundation

// Access (items 2622 and 2623): where every row of the page stands, and what iOS lets this phone's Dot Next reach.

extension DaemonAPI {
    /// Every row of Access, in the page's order.
    public func access() async throws(DaemonRequestError) -> AccessView { try await get("/api/access", query: []) }

    /// Tells the Mac what iOS lets Dot Next reach now. Only a phone's key may.
    public func tellAccess(_ report: AccessReport) async throws(DaemonRequestError) {
        try await sendVoid("PUT", "/api/phone/access", body: Self.json(report))
    }
}
