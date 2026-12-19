import Foundation

public struct FullDoctorReport: Decodable, Sendable {
    public enum State: String, Decodable, Sendable { case never, running, done, timedOut = "timed_out" }
    public let state: State
    public let ranAt: Double?
    public let startedAt: Double?
    public let checks: [SystemCheck]
    public let problem: String?
    enum CodingKeys: String, CodingKey { case state, ranAt = "ran_at", startedAt = "started_at", checks, problem }
}

public enum FullDoctorReadback: Sendable, Equatable { case alreadyRunning, unconfirmed }
public enum FullDoctorReply: Sendable {
    case answered(FullDoctorReport)
    case readBack(FullDoctorReadback, Result<FullDoctorReport, DaemonRequestError>)
}

extension DaemonAPI {
    public func lastFullCheck() async throws(DaemonRequestError) -> FullDoctorReport {
        try await get("/api/doctor/full", query: [])
    }

    /// One confirmed POST. A readback is the Mac's latest snapshot, not a receipt for this request.
    public func runFullCheck() async throws(DaemonRequestError) -> FullDoctorReply {
        let path = "/api/doctor/full"
        let reason: FullDoctorReadback
        do throws(DaemonRequestError) {
            return .answered(try await slowSend("POST", path, body: nil, wait: 180))
        } catch {
            switch error {
            case .status(path, 409, _): reason = .alreadyRunning
            case .transport(path, _), .undecodable(path, _): reason = .unconfirmed
            default: throw error
            }
        }
        do throws(DaemonRequestError) { return .readBack(reason, .success(try await lastFullCheck())) }
        catch { return .readBack(reason, .failure(error)) }
    }
}
