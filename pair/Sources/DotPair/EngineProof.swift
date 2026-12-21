import CryptoKit
import Foundation

/// A proof failure is not an error from the requested operation: for example a proof's 422 must never mean
/// "no pairing code". Do not echo the contents of an unverified response to the pairing window.
struct EngineProofError: Error, CustomStringConvertible {
    let description: String
}

/// Pair talks only to its configured local address; neither a proof nor an authorized request follows a redirect.
final class PairNoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void
    ) {
        completionHandler(nil)
    }
}

/// The installation-key form of the existing GET /api/proof contract (no phone identifier).
func acceptsInstallationProof(_ proof: String, token: String, nonce: String) -> Bool {
    guard !token.isEmpty, proof.utf8.count == 64 else { return false }
    let bytes = HMAC<SHA256>.authenticationCode(for: Data("dot daemon proof\n\(nonce)".utf8),
                                                  using: SymmetricKey(data: Data(token.utf8)))
    return proof == bytes.map { String(format: "%02x", $0) }.joined()
}

extension EngineClient {
    /// Deliberately uncached: the next call may address a restarted service or use a rotated installation key.
    func prove(endpoint: URL, token: String) async throws {
        struct Answer: Decodable { let proof: String }
        guard !token.isEmpty else { throw EngineProofError(description: "The installation token is empty.") }
        var random = SystemRandomNumberGenerator()
        let nonce = (0..<32).map { _ in String(format: "%02x", UInt8.random(in: 0...255, using: &random)) }.joined()
        let url = endpoint.appendingPathComponent("api/proof").appending(queryItems: [URLQueryItem(name: "nonce", value: nonce)])
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 8)
        request.httpShouldHandleCookies = false
        let (bytes, response) = try await session.bytes(for: request, delegate: PairNoRedirect())
        defer { bytes.task.cancel() }
        let status = (response as? HTTPURLResponse)?.statusCode
        guard status == 200 else {
            throw EngineProofError(description: "Dot could not verify the local engine (proof status \(status.map(String.init) ?? "unknown")).")
        }
        // A normal answer fits in 80 bytes. Bound the response before buffering unverified data.
        var data = Data()
        for try await byte in bytes {
            guard data.count < 1024 else { throw EngineProofError(description: "The local engine’s proof response is too large.") }
            data.append(byte)
        }
        guard let answer = try? JSONDecoder().decode(Answer.self, from: data),
              acceptsInstallationProof(answer.proof, token: token, nonce: nonce) else {
            throw EngineProofError(description: "The local engine did not prove that it holds this installation’s key.")
        }
    }
}
