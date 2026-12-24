import Foundation
import XCTest

@testable import DotEngine

/// Settings › Access › Passwords on the phone: the routes it calls with their bodies (a secret is sent only when written, never read
/// back), and the pure checks of its forms, the same as the web's `vaultcard.js` and the daemon's `cards.py`.
final class VaultTests: XCTestCase {
    private static let host: String = "vault.test"

    override func setUp() {
        super.setUp()
        ActivityDaemon.reset()
    }

    private func api() -> DaemonAPI {
        let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ActivityDaemon.self]
        let session: URLSession = URLSession(configuration: configuration)
        return DaemonAPI(host: DaemonHost(name: Self.host, origin: URL(string: "https://\(Self.host)")!), key: "k", session: session, streamSession: session)
    }

    private func sent(_ line: String) throws -> [String: Any] {
        let seen: ActivityDaemon.Seen = try XCTUnwrap(ActivityDaemon.seen.last { $0.line == line })
        return try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(seen.body)) as? [String: Any])
    }

    private static let login: String =
        #"{"id":"vlt_1","kind":"login","label":"github.com","website":"https://github.com","username":"senol","brand":null,"last4":null,"nickname":null,"fields":{},"created_at":1,"updated_at":2}"#

    // MARK: Routes

    func testTheListDecodesTheDaemonsRecordsWithNoSecret() async throws {
        ActivityDaemon.answer(
            "GET /api/vault/items", 200,
            #"{"items":[\#(Self.login),{"id":"vlt_2","kind":"card","label":"Travel","website":null,"username":null,"brand":"visa","last4":"4242","nickname":"Travel","fields":{"city":"Oulu"},"created_at":1,"updated_at":2}],"counts":{"login":1,"card":1,"contact":0}}"#
        )
        let listing: VaultListing = try await api().vaultItems()
        XCTAssertEqual(listing.items.map(\.kind), [.login, .card])
        XCTAssertEqual(listing.items[1].last4, "4242")
        XCTAssertEqual(listing.items[1].fields["city"], "Oulu")
        XCTAssertEqual(listing.counts["card"], 1)
    }

    func testANewLoginSendsItsPasswordAndAnEditLeftAloneKeepsIt() async throws {
        ActivityDaemon.answer("POST /api/vault/items", 200, Self.login)
        _ = try await api().addVaultItem(.login(VaultLoginDraft(website: "github.com", username: "senol", password: "hunter2", notes: nil)))
        let made: [String: Any] = try sent("POST /api/vault/items")
        XCTAssertEqual(made["kind"] as? String, "login")
        XCTAssertEqual(made["password"] as? String, "hunter2")
        XCTAssertNil(made["notes"], "notes left empty are not sent")

        ActivityDaemon.answer("PUT /api/vault/items/vlt_1", 200, Self.login)
        _ = try await api().changeVaultItem("vlt_1", .login(VaultLoginDraft(website: "github.com", username: "dogan", password: nil, notes: nil)))
        let changed: [String: Any] = try sent("PUT /api/vault/items/vlt_1")
        XCTAssertEqual(changed["username"] as? String, "dogan")
        XCTAssertFalse(changed.keys.contains("password"), "an empty password box keeps the saved one")
    }

    func testACardSendsOnlyThePartsWrittenAndAnEmptyBillingTakesItAway() async throws {
        ActivityDaemon.answer("PUT /api/vault/items/vlt_2", 200, Self.login.replacingOccurrences(of: #""kind":"login""#, with: #""kind":"card""#))
        _ = try await api().changeVaultItem("vlt_2", .card(VaultCardDraft(number: nil, expiry: "08/29", code: nil, name: nil, nickname: "Work", billing: [:])))
        let body: [String: Any] = try sent("PUT /api/vault/items/vlt_2")
        XCTAssertEqual(Set(body.keys), ["kind", "expiry", "nickname", "billing"])
        XCTAssertEqual((body["billing"] as? [String: String])?.isEmpty, true)
    }

    func testAContactAndADeleteReachTheirRoutes() async throws {
        ActivityDaemon.answer("POST /api/vault/items", 200, Self.login)
        _ = try await api().addVaultItem(.contact(VaultContactDraft(label: "Home", fields: ["city": "Oulu"])))
        let body: [String: Any] = try sent("POST /api/vault/items")
        XCTAssertEqual(body["kind"] as? String, "contact")
        XCTAssertEqual((body["fields"] as? [String: String])?["city"], "Oulu")
        ActivityDaemon.answer("DELETE /api/vault/items/vlt_1", 200, #"{"id":"vlt_1"}"#)
        let removed: VaultRemoved = try await api().removeVaultItem("vlt_1")
        XCTAssertEqual(removed.id, "vlt_1")
    }

    // MARK: Kept keys (item 4079)

    func testASecretCardSendsKeepOnlyWhenItIsOnAndReadsWhatWasNotKept() async throws {
        let line: String = "POST /api/approvals/apr_1/secret"
        ActivityDaemon.answer(line, 200, #"{"id":"apr_1","status":"approved"}"#)
        let older: SecretGiven = try await api().giveSecret(approval: "apr_1", value: "made-up-value", keep: false)
        XCTAssertNil(older.notKept, "a Mac before the item names nothing")
        XCTAssertEqual(Set(try sent(line).keys), ["value"], "a Mac before the item refuses a field it does not know")

        ActivityDaemon.answer(line, 200, #"{"id":"apr_1","status":"approved","not_kept":[{"name":"DEMO_TOKEN","reason":"keychain"}]}"#)
        let given: SecretGiven = try await api().giveSecret(approval: "apr_1", value: "made-up-value", keep: true)
        XCTAssertEqual(given.notKept, [NotKept(name: "DEMO_TOKEN", reason: "keychain")])
        XCTAssertEqual(try sent(line)["keep"] as? Bool, true)

        _ = try await api().giveSecrets(approval: "apr_1", answers: [(name: "A", value: "made-up-value")], keep: false)
        XCTAssertEqual(Set(try sent(line).keys), ["answers"])
        _ = try await api().giveSecrets(approval: "apr_1", answers: [(name: "A", value: "made-up-value")], keep: true)
        XCTAssertEqual(try sent(line)["keep"] as? Bool, true)
    }

    func testTheKeptKeysAreListedAndDeleted() async throws {
        ActivityDaemon.answer(
            "GET /api/vault/keys", 200,
            #"{"keys":[{"id":"k1","name":"DEMO_TOKEN","label":"Demo token","kind":"secret","created_at":1,"last_used_at":2,"last_used_thread_id":"thr_1"}]}"#)
        let keys: [SavedKey] = try await api().savedKeys()
        XCTAssertEqual(
            keys, [SavedKey(id: "k1", name: "DEMO_TOKEN", label: "Demo token", kind: "secret", createdAt: 1, lastUsedAt: 2, lastUsedThreadId: "thr_1")])
        XCTAssertTrue(savedKeyMatches(keys[0], query: "demo"))
        XCTAssertTrue(savedKeyMatches(keys[0], query: "token demo_"), "every word, in the label or the name")
        XCTAssertFalse(savedKeyMatches(keys[0], query: "github"))
        ActivityDaemon.answer("DELETE /api/vault/keys/k1", 200, #"{"id":"k1"}"#)
        let removed: VaultRemoved = try await api().removeSavedKey("k1")
        XCTAssertEqual(removed.id, "k1")
    }

    func testAMacWithoutTheKeysRouteHasNoKeysAndAnyOtherFailureIsSaid() async throws {
        ActivityDaemon.answer("GET /api/vault/keys", 404, #"{"detail":"Not Found"}"#)
        let none: [SavedKey] = try await api().savedKeys()
        XCTAssertEqual(none, [])
        ActivityDaemon.answer("GET /api/vault/keys", 500, #"{"message":"the list could not be read","context":{}}"#)
        do {
            _ = try await api().savedKeys()
            XCTFail("a failed read is no empty list")
        } catch {
            XCTAssertEqual((error as? DaemonRequestError)?.statusCode, 500)
        }
    }

    /// A draft printed, dumped or logged names no secret.
    func testADraftNeverSaysItsSecrets() {
        let login: VaultLoginDraft = VaultLoginDraft(website: "github.com", username: "senol", password: "hunter2", notes: "pin 1234")
        let card: VaultCardDraft = VaultCardDraft(number: "4242424242424242", expiry: "08/29", code: "123", name: "S D", nickname: "Travel", billing: nil)
        for text in [String(describing: login), String(reflecting: login), String(describing: VaultDraft.login(login)), dumped(login)] {
            XCTAssertFalse(text.contains("hunter2") || text.contains("1234"), text)
        }
        for text in [String(describing: card), String(reflecting: card), String(describing: VaultDraft.card(card)), dumped(card)] {
            XCTAssertFalse(text.contains("4242") || text.contains("123") || text.contains("08/29"), text)
        }
    }

    private func dumped(_ value: some Any) -> String {
        var out: String = ""
        dump(value, to: &out)
        return out
    }

    // MARK: Card checks

    func testACardNumberIsCheckedByItsDigitsLengthAndCheckDigit() {
        XCTAssertNil(cardNumberProblem("4242 4242 4242 4242", finished: true))
        XCTAssertEqual(cardNumberProblem("4242 4242 4242 4241", finished: true), .checkDigit)
        XCTAssertEqual(cardNumberProblem("4242-abcd", finished: false), .notDigits)
        XCTAssertNil(cardNumberProblem("4242", finished: false), "still being typed")
        XCTAssertEqual(cardNumberProblem("4242", finished: true), .length)
        XCTAssertEqual(cardNumberProblem(String(repeating: "4", count: 20), finished: false), .length)
    }

    func testABrandIsNamedByTheFirstDigitsAndTheNumberGroupedAsPrinted() {
        XCTAssertEqual(cardBrand("4242424242424242"), "visa")
        XCTAssertEqual(cardBrand("5555555555554444"), "mastercard")
        XCTAssertEqual(cardBrand("2223003122003222"), "mastercard")
        XCTAssertEqual(cardBrand("378282246310005"), "amex")
        XCTAssertEqual(cardBrand("6011111111111117"), "discover")
        XCTAssertEqual(cardBrand("9792000000000000"), "troy")
        XCTAssertEqual(cardBrand("1234"), "other")
        XCTAssertEqual(cardNumberTyping("378282246310005"), "3782 822463 10005")
        XCTAssertEqual(cardNumberTyping("42424242x4242"), "4242 4242 4242")
        XCTAssertEqual(cardNumberTyping(String(repeating: "4", count: 25)).filter(\.isNumber).count, 19)
    }

    func testAnExpiryIsReadAndJudgedOnTheMonthItIs() {
        let today: CardExpiry = CardExpiry(month: 11, year: 2026)
        XCTAssertEqual(cardExpiry("08/29"), CardExpiry(month: 8, year: 2029))
        XCTAssertEqual(cardExpiry("12 / 2027"), CardExpiry(month: 12, year: 2027))
        XCTAssertEqual(cardExpiry("1227"), CardExpiry(month: 12, year: 2027))
        XCTAssertNil(cardExpiry("13/27"))
        XCTAssertNil(expiryProblem("11/26", today: today, finished: true), "good to the end of its month")
        XCTAssertEqual(expiryProblem("10/26", today: today, finished: true), .expired)
        XCTAssertEqual(expiryProblem("01/52", today: today, finished: true), .tooFar)
        XCTAssertNil(expiryProblem("0", today: today, finished: false), "still being typed")
        XCTAssertEqual(expiryProblem("0", today: today, finished: true), .unreadable)
        XCTAssertEqual(expiryProblem("ab", today: today, finished: false), .unreadable)
    }

    func testAnExpiryIsShapedAsItIsTyped() {
        XCTAssertEqual(expiryTyping("8", deleting: false), "08/")
        XCTAssertEqual(expiryTyping("082", deleting: false), "08/2")
        XCTAssertEqual(expiryTyping("0829", deleting: false), "08/29")
        XCTAssertEqual(expiryTyping("08", deleting: true), "08")
        XCTAssertEqual(expiryTyping("08/2029", deleting: false), "08/29")
        XCTAssertEqual(expiryTyping("1", deleting: false), "1")
    }

    func testACodeAnEmailAndAWebsiteAreChecked() {
        XCTAssertTrue(securityCodeHolds(""))
        XCTAssertTrue(securityCodeHolds("123"))
        XCTAssertTrue(securityCodeHolds("1234"))
        XCTAssertFalse(securityCodeHolds("12"))
        XCTAssertFalse(securityCodeHolds("12a"))
        XCTAssertTrue(vaultEmailHolds(""))
        XCTAssertTrue(vaultEmailHolds("a@b.fi"))
        XCTAssertFalse(vaultEmailHolds("a@b"))
        XCTAssertTrue(vaultWebsiteHolds(" github.com "))
        XCTAssertFalse(vaultWebsiteHolds("git hub.com"))
        XCTAssertFalse(vaultWebsiteHolds("  "))
    }

    // MARK: The list

    private func item(_ id: String, _ kind: VaultKind, label: String, username: String? = nil, fields: [String: String] = [:]) -> VaultItem {
        VaultItem(id: id, kind: kind, label: label, website: nil, username: username, brand: nil, last4: nil, nickname: nil, fields: fields, createdAt: 0, updatedAt: 0)
    }

    func testASearchNeedsEveryWordAnywhereFoldedForTurkish() {
        let home: VaultItem = item("c1", .contact, label: "Ev", fields: ["city": "İstanbul", "phone": "+358 40 123"])
        XCTAssertTrue(vaultItemMatches(home, query: "istanbul ev", shown: []))
        XCTAssertTrue(vaultItemMatches(home, query: "stan", shown: []), "a word anywhere, as the web finds it")
        XCTAssertFalse(vaultItemMatches(home, query: "istanbul work", shown: []))
        XCTAssertTrue(vaultItemMatches(home, query: "  ", shown: []))
        let card: VaultItem = item("k1", .card, label: "Visa •••• 4242")
        XCTAssertTrue(vaultItemMatches(card, query: "visa", shown: ["Visa •••• 4242"]))
    }

    func testTheListIsGroupedByKindInTheDaemonsOrder() {
        let items: [VaultItem] = [item("c1", .contact, label: "Home"), item("l2", .login, label: "b.com"), item("l1", .login, label: "a.com")]
        let groups: [VaultGroup] = vaultGroups(items)
        XCTAssertEqual(groups.map(\.kind), [.login, .contact], "no empty card group")
        XCTAssertEqual(groups[0].items.map(\.id), ["l2", "l1"])
    }

    /// 200 items are filtered and grouped in 10 ms on a Mac (the whole test, items made, on 2026-11-28). The bound is 25
    /// times that, for a shared runner under load: it catches a search that grows by an order or more; no test bounds a
    /// smaller slowdown of the search.
    func testTwoHundredItemsAreFoundAndGroupedUnderAQuarterSecond() {
        let items: [VaultItem] = (0..<200).map { index in
            item("v\(index)", VaultKind.allCases[index % 3], label: "site\(index).example.com", username: "owner\(index)@example.com", fields: ["city": "Oulu"])
        }
        let start: ContinuousClock.Instant = ContinuousClock.now
        let found: [VaultItem] = items.filter { vaultItemMatches($0, query: "example 1", shown: []) }
        let groups: [VaultGroup] = vaultGroups(found)
        let took: Duration = ContinuousClock.now - start
        XCTAssertFalse(groups.isEmpty)
        XCTAssertLessThan(took, .milliseconds(250), "filtering 200 items took \(took)")
    }
}
