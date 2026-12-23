import Foundation

/// A request to the daemon that did not succeed.
public enum DaemonRequestError: Error, CustomStringConvertible, Equatable {
    /// The daemon answered with a status other than 2xx.
    case status(path: String, code: Int, body: String)
    /// The request did not reach the daemon or got no HTTP answer.
    case transport(path: String, underlying: URLError)
    /// The answer came but could not be read as the contract says.
    case undecodable(path: String, detail: String)
    /// What answers at the saved address answered `GET /api/proof` with a well-formed proof that is not this phone's
    /// key's, so the key was not sent. It cannot tell an address that moved to another device from a Mac that removed
    /// this phone (the daemon answers an unlisted phone with a proof under a random secret, `routes_system.py`).
    case unproven(host: String)
    /// `GET /api/proof` got an answer that is neither a proof nor a known refusal (a status other than 404 that is not
    /// transient, words that do not read): the key was not sent, and the next connection asks again.
    case proofUnanswered(host: String, detail: String)
    /// What answers at the saved address has no `GET /api/proof` (404): a Dot from before the proof, "Update Dot on your
    /// Mac". The key was not sent. It carries no status code on purpose: a caller that reads a 404 of its own route as
    /// "already gone" (a stop, a queued message removed) must never take a proof the address did not give for that.
    case daemonTooOld(host: String)

    public var description: String {
        switch self {
        case .status(let path, let code, let body): "\(path) answered \(code): \(body.prefix(300))"
        case .transport(let path, let underlying): "\(path) failed: \(underlying.code.rawValue) \(underlying.localizedDescription)"
        case .undecodable(let path, let detail): "\(path) answered what the app cannot read: \(detail.prefix(300))"
        case .unproven(let host): "\(host) did not prove it holds this phone's key, so the key was not sent"
        case .proofUnanswered(let host, let detail): "\(host) answered the proof with neither a proof nor a refusal: \(detail.prefix(300))"
        case .daemonTooOld(let host): "\(host) has no /api/proof (a Dot too old for this app), so the key was not sent"
        }
    }

    /// 4xx other than 408 and 429 will not change on a retry; neither will an answer the app cannot read nor a proof
    /// of another key. An unreadable answer to the proof says nothing of whose address this is, so it is asked again.
    public var isRetryable: Bool {
        switch self {
        case .status(_, let code, _): code >= 500 || code == 408 || code == 429
        case .transport, .proofUnanswered: true
        case .undecodable, .unproven, .daemonTooOld: false
        }
    }

    public var statusCode: Int? {
        if case .status(_, let code, _) = self { return code }
        return nil
    }

    /// The daemon's own words of a refusal, at most 160 characters; empty when it gave none. Dot's errors carry
    /// `{"message": ..., "context": ...}` (`server/app.py`); FastAPI's own (an unknown route) carry `{"detail": ...}`.
    /// Empty for a call the proof stopped (item 2957): no daemon gave words for it, and the app says it in its own.
    public var detail: String {
        guard case .status(_, _, let body) = self, let data: Data = body.data(using: .utf8),
            let answer: ErrorBody = try? JSONDecoder().decode(ErrorBody.self, from: data)
        else { return "" }
        return String((answer.message ?? answer.detail ?? "").prefix(160))
    }

    /// Why the daemon refused (`context.reason`: a secret card's 422, item 3782; the live screen's 403, item 3799);
    /// `nil` when none is given.
    public var contextReason: String? {
        guard case .status(_, _, let body) = self, let data: Data = body.data(using: .utf8),
            let answer: ErrorBody = try? JSONDecoder().decode(ErrorBody.self, from: data)
        else { return nil }
        return answer.context?.reason
    }

    /// The place of the device post the daemon keeps (`context.kept` of the 409 to one with a lower place, item 3725);
    /// `nil` for any other answer.
    public var keptOrder: Int? {
        guard case .status(_, 409, let body) = self, let data: Data = body.data(using: .utf8),
            let answer: ErrorBody = try? JSONDecoder().decode(ErrorBody.self, from: data)
        else { return nil }
        return answer.context?.kept
    }

    /// Whether the live screen was refused because macOS has not granted Screen Recording on the Mac (403 with
    /// `context.reason` `permission`, item 3799): a new try answers the same until the owner grants it.
    public var refusedForScreenRecording: Bool {
        statusCode == 403 && contextReason == BlackReason.permission.rawValue
    }

    /// Whether the daemon refused this because the caller is a phone (`PhoneRefused`: 403 with `context.phone`).
    public var refusedToAPhone: Bool {
        guard case .status(_, 403, let body) = self, let data: Data = body.data(using: .utf8),
            let answer: ErrorBody = try? JSONDecoder().decode(ErrorBody.self, from: data)
        else { return false }
        return answer.context?.phone == true
    }

    /// Whether a Face ID yes of this phone was refused because the Mac does not trust its key yet (`context.code`
    /// `face_id_not_trusted`, item 3947): the owner trusts it in Dot Pair, and then the same yes can be given again.
    public var faceIdNotTrusted: Bool {
        guard case .status(_, _, let body) = self, let data: Data = body.data(using: .utf8),
            let answer: ErrorBody = try? JSONDecoder().decode(ErrorBody.self, from: data)
        else { return false }
        return answer.context?.code == "face_id_not_trusted"
    }

    /// Tries left on the pairing code from an older daemon (`context.tries_left` of `POST /api/phone/pair`); `nil`
    /// when the answer carries none, as today's uniform refusal does. Zero from an older daemon means the code was
    /// used up, used or out of date.
    public var pairingTriesLeft: Int? {
        guard case .status(_, _, let body) = self, let data: Data = body.data(using: .utf8),
            let answer: ErrorBody = try? JSONDecoder().decode(ErrorBody.self, from: data)
        else { return nil }
        return answer.context?.triesLeft
    }
}

private struct ErrorBody: Decodable {
    let message: String?
    let detail: String?
    let context: ErrorContext?
}

private struct ErrorContext: Decodable {
    let phone: Bool?
    let triesLeft: Int?
    let reason: String?
    let kept: Int?
    let code: String?

    enum CodingKeys: String, CodingKey {
        case phone
        case triesLeft = "tries_left"
        case reason
        case kept
        case code
    }
}
