import XCTest

@testable import DotEngine

// sha256(b"QUJD").hexdigest(), as the daemon computes it.
private let keyDigestOfQUJD: String = "d9cae0dbdbf078b2020e2abe5fcd74bc1edba83c35f6b8a86d638ed9b8d3d1f9"

/// Item 2339: a payment's proof and the payment keys as the daemon reads and writes them.
final class PaymentProofTests: XCTestCase {
    func testAPhonesProofIsWrittenAsTheDaemonReadsIt() throws {
        let body: [String: JSONValue] = try JSONDecoder().decode(
            [String: JSONValue].self, from: DaemonAPI.json(ProvenDecisionBody(approve: true, note: "", proof: PaymentProofBody(phone: "ph_1", signature: "c2ln"))))
        guard case .object(let proof)? = body["proof"] else { return XCTFail("no proof") }
        XCTAssertEqual(Set(proof.keys), ["kind", "key_id", "signature", "client_data", "authenticator_data"])
        XCTAssertEqual(proof["kind"], .string("phone"))
        XCTAssertEqual(paymentMessage(approval: "apr_1"), Data("dot-payment:apr_1".utf8))
        XCTAssertEqual(passkeyMessage(passkey: "pk_1"), Data("dot-passkey:pk_1".utf8))
        XCTAssertEqual(phoneId(ofKey: "phone.0123456789ab.\(String(repeating: "x", count: 43))"), "0123456789ab")
        XCTAssertNil(phoneId(ofKey: "a-mac-token"))
        // The daemon's key_message: the SHA-256 of the key's base64, hex (sha256("QUJD") at the top).
        XCTAssertEqual(
            keyMessage(phone: "0123456789ab", publicKey: "QUJD"),
            Data("dot-payment-key:0123456789ab:\(keyDigestOfQUJD)".utf8))
    }

    /// The vector Dot Pair's tests hold too (`FaceKeyTests`): both must show the owner the same code (item 3947).
    func testTheCodeOfAFaceIdKeyIsTheOneDotPairShows() {
        let point: Data = Data([4] + (0..<64).map { UInt8($0) })
        XCTAssertEqual(comparisonCode(point: point), "6BCD A99D 58E5 962B")
        XCTAssertEqual(comparisonCode(publicKey: point.base64EncodedString()), "6BCD A99D 58E5 962B")
        XCTAssertNil(comparisonCode(publicKey: "not base64!"))
    }

    func testThePaymentKeysReadAsTheDaemonWritesThem() throws {
        let view: PaymentKeysView = try JSONDecoder().decode(
            PaymentKeysView.self,
            from: Data(#"{"phones":["ph_1"],"pending":[{"phone_id":"ph_2","public_key":"k2","added_at":2.0}],"passkeys":[{"id":"pk_1","credential_id":"c","public_key":"k","rp_id":"mac.ts.net","origin":"https://mac.ts.net","label":"Mac","created_at":1.0,"confirmed_by":null}],"sent":null}"#.utf8))
        XCTAssertEqual(view.pending.first?.phoneId, "ph_2")
        XCTAssertEqual(view.phones, ["ph_1"])
        XCTAssertNil(view.passkeys.first?.confirmedBy)
    }
}
