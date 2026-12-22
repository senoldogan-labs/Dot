import Foundation
import Testing
import PairCore

private let records: [VaultRecord] = [
    VaultRecord(id: "1", kind: "login", label: "Bank", website: "bank.example.com", username: "me@example.org"),
    VaultRecord(id: "2", kind: "login", label: "Shop", website: nil, username: nil),
    VaultRecord(id: "3", kind: "card", label: "Bank card", website: nil, username: nil),
]

@Test func onlyLoginsAreListedAndSearchedBySiteNameOrAccount() {
    #expect(logins(records, matching: "").map(\.id) == ["1", "2"])
    #expect(logins(records, matching: "BANK").map(\.id) == ["1"])
    #expect(logins(records, matching: "example.org").map(\.id) == ["1"])
    #expect(logins(records, matching: "shop").map(\.id) == ["2"])
}

@Test func theImportReportSaysWhatWasTakenAndWhatWasNot() throws {
    let answer = #"""
    {"format":"chrome","rows":9,"imported":5,"skipped":[{"reason":"no password","count":2},
    {"reason":"already saved","count":1}],"notes_left_out":1,"stopped":"the Keychain is locked","updated":1,
    "updated_logins":["example.com (me)"]}
    """#
    let report = try JSONDecoder().decode(ImportReport.self, from: Data(answer.utf8))

    #expect(
        importLines(report, words: englishPasswordWords) == [
            "Taken: 5 (chrome)",
            "Passwords updated: 1 (example.com (me))",
            "Left out: 3 of 9 rows. no password (2), already saved (1)",
            "Saved without their notes, which were too long: 1",
            "The import stopped: the Keychain is locked",
        ]
    )
    #expect(importLines(report, words: turkishPasswordWords)[2] == "9 satırdan 3 tanesi alınmadı. no password (2), already saved (1)")
}
