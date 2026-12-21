import XCTest

@testable import DotEngine

/// What a failed pairing means (item 3123): the pure mapping from what the daemon answers today.
final class PairingTests: XCTestCase {
    private func status(_ code: Int, _ body: String = "{}") -> DaemonRequestError {
        .status(path: "/api/phone/pair", code: code, body: body)
    }

    func testAnOlderDaemonSaysHowManyTriesAreLeftOrThatTheCodeIsGone() {
        let refused: DaemonRequestError = status(403, #"{"message":"wrong","context":{"tries_left":3}}"#)
        XCTAssertEqual(pairingFailure(refused), .codeRefused(triesLeft: 3))
        XCTAssertEqual(refused.pairingTriesLeft, 3)
        XCTAssertEqual(pairingFailure(status(403, #"{"message":"wrong","context":{"tries_left":0}}"#)), .codeGone)
    }

    func testAUniformRefusalDoesNotClaimTheCodeIsGone() {
        XCTAssertEqual(pairingFailure(status(403, #"{"message":"wrong","context":{}}"#)), .codeWrong)
        XCTAssertEqual(pairingFailure(status(403, "not json")), .codeWrong)
    }

    func testTheMacsOwnRefusalsKeepTheirSentences() {
        XCTAssertEqual(pairingFailure(status(423)), .pairingPaused)
        XCTAssertEqual(pairingFailure(status(422)), .tooManyPhones)
        XCTAssertEqual(pairingFailure(status(429)), .tooManyTries)
        XCTAssertEqual(pairingFailure(status(404)), .daemonTooOld)
    }

    func testAFaultOnTheMacIsNotTheCodesFault() {
        guard case .daemonFault = pairingFailure(status(500)) else { return XCTFail("a 5xx is the Mac's fault") }
        guard case .daemonFault = pairingFailure(.undecodable(path: "/api/phone/pair", detail: "words")) else {
            return XCTFail("an unreadable answer is the Mac's fault")
        }
    }

    func testNoNetworkOnThisPhoneIsNotAnUnreachableMac() {
        for code: URLError.Code in [.notConnectedToInternet, .networkConnectionLost, .dataNotAllowed, .internationalRoamingOff] {
            guard case .networkFailed = pairingFailure(.transport(path: "/api/phone/pair", underlying: URLError(code))) else {
                return XCTFail("\(code) is this phone's network")
            }
        }
        for code: URLError.Code in [.cannotConnectToHost, .timedOut, .cannotFindHost] {
            guard case .unreachable = pairingFailure(.transport(path: "/api/phone/pair", underlying: URLError(code))) else {
                return XCTFail("\(code) leaves the hop to the diagnosis")
            }
        }
    }
}
