import XCTest

@testable import DotEngine

/// The services Dot knows by their address (the owner's grouped approval card of 2026-11-28).
final class ServiceRulesTests: XCTestCase {
    func testAPageOfAKnownServiceIsReadFromItsAddressAlone() {
        XCTAssertEqual(knownService(address: "https://x.com/compose/post"), .x)
        XCTAssertEqual(knownService(address: "https://mobile.twitter.com/home"), .x)
        XCTAssertEqual(knownService(address: "https://github.com/senoldogann/Dot/pull/1"), .github)
        XCTAssertEqual(knownService(address: "https://tr.linkedin.com/in/someone"), .linkedin)
        XCTAssertEqual(knownService(address: "https://www.instagram.com/p/abc"), .instagram)
        XCTAssertNil(knownService(address: "https://x.com.evil.example/"))
        XCTAssertNil(knownService(address: "https://notx.com/"))
        XCTAssertNil(knownService(address: "rm -rf ~/x.com"))
        XCTAssertNil(knownService(address: "javascript:alert(1)//x.com"))
        XCTAssertNil(knownService(address: ""))
    }

    func testAnAccountsPageIsItsHandleAndAPostOrTheServicesOwnPageIsNone() throws {
        let profile = { (address: String) in serviceProfile(URL(string: address)!) }
        XCTAssertEqual(profile("https://x.com/rashem48"), ServiceProfile(service: .x, handle: "rashem48"))
        XCTAssertEqual(profile("https://twitter.com/dg_codes_apps/"), ServiceProfile(service: .x, handle: "dg_codes_apps"))
        XCTAssertEqual(profile("https://github.com/senoldogann"), ServiceProfile(service: .github, handle: "senoldogann"))
        XCTAssertEqual(profile("https://www.linkedin.com/in/ada-lovelace-123"), ServiceProfile(service: .linkedin, handle: "ada-lovelace-123"))
        XCTAssertEqual(profile("https://www.instagram.com/some.one_/?hl=en"), ServiceProfile(service: .instagram, handle: "some.one_"))
        XCTAssertNil(profile("https://x.com/rashem48/status/2126075817050718234"))
        XCTAssertNil(profile("https://x.com/explore"))
        XCTAssertNil(profile("https://github.com/senoldogann/Dot"))
        XCTAssertNil(profile("https://github.com/settings"))
        XCTAssertNil(profile("https://www.linkedin.com/feed/"))
        XCTAssertNil(profile("https://x.com/a_handle_far_too_long"))
        XCTAssertNil(profile("https://example.com/rashem48"))
        // Inline, an account's link is its handle with the service's mark; a repository keeps `owner/repo`.
        XCTAssertEqual(inlineLinkLabel(URL(string: "https://x.com/rashem48")!), InlineLinkLabel(text: "rashem48", mark: .service(.x)))
        XCTAssertEqual(inlineLinkLabel(URL(string: "https://github.com/senoldogann/Dot")!), InlineLinkLabel(text: "senoldogann/Dot", mark: .github))
        XCTAssertEqual(inlineLinkLabel(URL(string: "https://x.com/rashem48/status/1")!), InlineLinkLabel(text: "x.com", mark: .site("x.com")))
    }

    func testWhatAStepOnAServiceDoesIsReadFromThePolicysFlags() {
        XCTAssertEqual(serviceAction(["public_post", "message_send"]), .post)
        XCTAssertEqual(serviceAction(["message_send"]), .message)
        XCTAssertEqual(serviceAction(["external_send"]), .message)
        XCTAssertEqual(serviceAction([]), .act)
    }

    private func record(_ id: String, run: String, flags: [String], target: String) -> ApprovalRecord {
        let args: [String: JSONValue] = [
            "kind": .string("browser_click"), "target": .string(target), "flags": .array(flags.map { JSONValue.string($0) }),
        ]
        return ApprovalRecord(
            id: id, runId: run, createdAt: 1, status: "pending", tool: "browser_act", summary: "click 'Post'", severity: "high", args: args, note: nil,
            keptUntil: nil, decidedBy: nil)
    }

    func testAnApprovalOnAServicesPageNamesTheServiceAndAllowAllTakesTheRunsStepsThatMayHold() {
        let post: ApprovalRecord = record("a", run: "run_1", flags: ["public_post"], target: "https://x.com/compose/post")
        let shown: DockEntry = DockEntry(ask: ask(of: post, chatRuns: ["run_1"]), phase: .pending)
        XCTAssertEqual(shown.ask.service, .x)
        XCTAssertEqual(shown.ask.flags, ["public_post"])
        let entries: [DockEntry] = [
            shown,
            DockEntry(ask: ask(of: record("b", run: "run_1", flags: ["public_post"], target: "https://x.com/compose/post"), chatRuns: ["run_1"]), phase: .pending),
            DockEntry(ask: ask(of: record("c", run: "run_2", flags: ["public_post"], target: "https://x.com/compose/post"), chatRuns: ["run_1"]), phase: .pending),
            DockEntry(ask: ask(of: record("d", run: "run_1", flags: ["public_post"], target: "https://x.com/compose/post"), chatRuns: ["run_1"]), phase: .submitting),
            DockEntry(ask: ask(of: record("e", run: "run_1", flags: ["financial"], target: "https://x.com/i/premium"), chatRuns: ["run_1"]), phase: .pending),
        ]
        XCTAssertEqual(allowAllGroup(shown: shown, entries: entries).map(\.id), ["a", "b"])
        // A payment is answered alone and offers no Allow all; one waiting step of its run is no group.
        XCTAssertEqual(allowAllGroup(shown: entries[4], entries: entries), [])
        XCTAssertEqual(allowAllGroup(shown: entries[2], entries: entries), [])
        XCTAssertEqual(allowAllGroup(shown: shown, entries: [shown]), [])
        // A page of no known service, and a command, name none.
        XCTAssertNil(ask(of: record("f", run: "run_1", flags: [], target: "https://example.com/"), chatRuns: []).service)
    }
}
