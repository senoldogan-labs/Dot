import Foundation
import PairCore
import Testing

private func tailnet(installed: Bool, running: Bool, name: String?, served: Bool, written: Bool) -> TailnetFacts {
    TailnetFacts(installed: installed, running: running, name: name, served: served, reached: served, written: written)
}

private let ready: TailnetFacts = tailnet(installed: true, running: true, name: "mac.tail.ts.net", served: true, written: true)

@Test func eachMissingStepIsNamedInOrder() {
    #expect(reach(engine: .unknown, phone: nil) == .checking)
    #expect(reach(engine: .notRunning, phone: nil) == .engineDown)
    #expect(reach(engine: .failing("401"), phone: nil) == .engineFailing)
    #expect(reach(engine: .up, phone: nil) == .checking)
    let none: TailnetFacts = tailnet(installed: false, running: false, name: nil, served: false, written: false)
    #expect(reach(engine: .up, phone: PhoneFacts(addresses: [], tailnet: none)) == .installTailscale)
    let signedOut: TailnetFacts = tailnet(installed: true, running: false, name: nil, served: false, written: false)
    #expect(reach(engine: .up, phone: PhoneFacts(addresses: [], tailnet: signedOut)) == .signInTailscale)
    let unserved: TailnetFacts = tailnet(installed: true, running: true, name: "m", served: false, written: true)
    #expect(reach(engine: .up, phone: PhoneFacts(addresses: [], tailnet: unserved)) == .setUpTailscale)
    #expect(reach(engine: .up, phone: PhoneFacts(addresses: [], tailnet: ready)) == .restartEngine)
    let phone: PhoneFacts = PhoneFacts(addresses: ["https://mac.tail.ts.net/"], tailnet: ready)
    #expect(reach(engine: .up, phone: phone) == .ready(host: "https://mac.tail.ts.net"))
}

/// The link must be the text the engine's `GET /api/phone/pair-qr` draws (Python's `urlencode`), which Dot Next's
/// `pairingStart` reads.
@Test func linkIsTheEnginesText() {
    #expect(
        pairLink(host: "https://mac.tail.ts.net", code: "7KQ2M9XD")
            == "dotnext://pair?host=https%3A%2F%2Fmac.tail.ts.net&code=7KQ2M9XD"
    )
    #expect(rawCode(shown: "7KQ2-M9XD") == "7KQ2M9XD")
}

@Test func countdownNeverGoesBelowZero() {
    #expect(secondsLeft(expiresAt: 1_000, now: 400.5) == 599)
    #expect(secondsLeft(expiresAt: 1_000, now: 1_200) == 0)
    #expect(clockText(seconds: 545) == "9:05")
    #expect(clockText(seconds: 600) == "10:00")
}

@Test func theNewPhoneIsFound() {
    let first: PairedPhone = PairedPhone(id: "a", name: "Old", pairedAt: 1, lastUsedAt: nil)
    let second: PairedPhone = PairedPhone(id: "b", name: "New", pairedAt: 2, lastUsedAt: nil)
    #expect(newlyPaired(before: [first], after: [first, second]) == second)
    #expect(newlyPaired(before: [first, second], after: [first, second]) == nil)
    #expect(newlyPaired(before: [first, second], after: [first]) == nil)
}

@Test func portComesFromTheServerTable() {
    #expect(enginePort(configText: "") == 8765)
    #expect(enginePort(configText: "[server]\nport = 9000 # moved\n") == 9000)
    #expect(enginePort(configText: "[browser]\nport = 9222\n[server]\nhost = \"127.0.0.1\"\n") == 8765)
    #expect(enginePort(configText: "[server]\nport = 70000\n") == 8765)
}

@Test func wordsFollowTheMacsLanguage() {
    #expect(words(languages: ["tr-TR", "en-US"]) == turkishWords)
    #expect(words(languages: ["de-DE", "en-GB"]) == englishWords)
    #expect(words(languages: ["fr-FR"]) == englishWords)
}

@Test func theEnginesAnswersDecode() throws {
    let phones: PairedPhones = try JSONDecoder().decode(
        PairedPhones.self,
        from: Data(#"{"phones":[{"id":"p1","name":"iPhone","paired_at":1.5,"last_used_at":null}],"limit":5}"#.utf8)
    )
    #expect(phones.phones.first?.name == "iPhone")
    let code: PairingCode = try JSONDecoder().decode(
        PairingCode.self, from: Data(#"{"code":"7KQ2-M9XD","expires_at":1700.0}"#.utf8)
    )
    #expect(code.expiresAt == 1700)
    let grants: GrantFacts = try JSONDecoder().decode(
        GrantFacts.self,
        from: Data(
            #"{"program":"Dot","accessibility":true,"input_events":true,"screen_recording":false,"panes":["screen_recording"],"titles":{},"service":true,"service_problem":null}"#
                .utf8
        )
    )
    #expect(firstMissingPane(grants) == "screen_recording")
}

@Test func theHeaderCountsPhonesInWords() {
    #expect(runningLine(words: turkishWords, phones: 0) == "Çalışıyor")
    #expect(runningLine(words: turkishWords, phones: 1) == "Çalışıyor · 1 telefon")
    #expect(runningLine(words: englishWords, phones: 3) == "Running · 3 phones")
}

/// Review of item 3137: a slow or refusing engine was shown as stopped, and Start Dot (`kickstart -k`) would kill it.
/// Only a refused connection is "not running"; a timeout, a 401 or a body that is not Dot's is a failing engine.
@Test func onlyARefusedConnectionIsAStoppedEngine() {
    #expect(engineState(connectionRefused: true, status: nil, saysDot: false, detail: "x") == .notRunning)
    #expect(engineState(connectionRefused: false, status: nil, saysDot: false, detail: "timed out") == .failing("timed out"))
    #expect(engineState(connectionRefused: false, status: 401, saysDot: false, detail: "401") == .failing("401"))
    #expect(engineState(connectionRefused: false, status: 200, saysDot: false, detail: "other") == .failing("other"))
    #expect(engineState(connectionRefused: false, status: 200, saysDot: true, detail: "") == .up)
}

/// The shapes of `GET /api/accounts` and `GET /api/vault` (item 3859), and the state each row says.
@Test func theSetupRowsSayWhatTheEngineHolds() throws {
    let mail: [MailProvider] = try JSONDecoder().decode(
        [MailProvider].self,
        from: Data(
            #"[{"id":"google","name":"Google","configured":true,"client_names":["ID"],"accounts":[{"address":"a@example.com","connected_at":1.0,"drafts":true}]}]"#
                .utf8
        )
    )
    #expect(mailState(mail) == .signedIn)
    #expect(mail.first?.accounts.first?.drafts == true)
    #expect(mailState([]) == .off)
    let vault: VaultFacts = try JSONDecoder().decode(
        VaultFacts.self,
        from: Data(#"{"cli":"/op","app":true,"connected":true,"vaults":[],"error":"the key ran out"}"#.utf8)
    )
    #expect(vaultState(vault) == .needsYou)
    let box: [VaultBox] = [VaultBox(name: "Shared with Dot", logins: 2)]
    #expect(vaultState(VaultFacts(cli: "/op", app: true, connected: true, vaults: box, error: nil)) == .signedIn)
    #expect(vaultState(VaultFacts(cli: nil, app: false, connected: false, vaults: [], error: nil)) == .off)
}

/// The shapes of `GET /api/channels` and `GET /api/voice/talk` (item 3859): a channel that cannot work says so.
@Test func theChannelAndTalkRowsSayWhatNeedsTheOwner() throws {
    let facts: ChannelsFacts = try JSONDecoder().decode(
        ChannelsFacts.self,
        from: Data(
            #"{"imessage":{"on":true,"handles":["+15550100"],"verifying":{"handle":"a@example.com","expires_at":2.0},"database":"no_database","automation":"not_open","problem":null,"program":"Dot"},"progress":true}"#
                .utf8
        )
    )
    #expect(facts.imessage.verifying?.handle == "a@example.com")
    #expect(messagesState(facts.imessage) == .needsYou)
    func channel(on: Bool, handles: [String], automation: AutomationAnswer) -> MessagesFacts {
        MessagesFacts(
            on: on, handles: handles, verifying: nil, database: .granted, automation: automation, problem: nil,
            program: nil
        )
    }
    #expect(messagesState(channel(on: true, handles: ["a"], automation: .allowed)) == .on)
    #expect(messagesState(channel(on: true, handles: ["a"], automation: .notOpen)) == .on)
    #expect(messagesState(channel(on: true, handles: ["a"], automation: .refused)) == .needsYou)
    #expect(messagesState(channel(on: true, handles: [], automation: .allowed)) == .needsYou)
    #expect(messagesState(channel(on: false, handles: ["a"], automation: .refused)) == .off)
    let talk: TalkFacts = try JSONDecoder().decode(
        TalkFacts.self, from: Data(#"{"live":true,"refusal":"missing_key","language":"tr","talking_in":null}"#.utf8)
    )
    #expect(talkState(talk) == .needsYou)
    #expect(talkState(TalkFacts(live: true, refusal: .talking)) == .on)
    #expect(talkState(TalkFacts(live: false, refusal: .off)) == .off)
    // Its switch stands on there, so its header may not say Off (item 3919).
    #expect(talkState(TalkFacts(live: true, refusal: .unavailable)) == .needsYou)
    #expect(talkState(TalkFacts(live: false, refusal: .unavailable)) == .off)
}
