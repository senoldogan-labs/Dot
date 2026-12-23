import Foundation
import PairCore
import Testing

private func app(_ name: String, _ origin: AppOrigin, _ state: AppState, service: String?) -> ConnectedApp {
    ConnectedApp(
        name: name, origin: origin, address: "", service: service, state: state, tools: [], error: nil, link: nil,
        signsIn: false
    )
}

private func offered(_ id: String, added: Bool, phone: Bool) -> AppService {
    AppService(
        id: id, name: id, does: "", url: nil, command: "npx \(id)", secrets: [], signsIn: false, added: added,
        setup: nil, phone: phone
    )
}

@Test func onlyWhatThisMacAddsIsListedBesideWhatIsAdded() {
    let listing = AppListing(
        servers: [app("time", .builtin, .ready, service: nil), app("aws", .connected, .ready, service: "aws")],
        services: [offered("aws", added: true, phone: false), offered("kubernetes", added: false, phone: false),
                   offered("notion", added: false, phone: true)]
    )
    #expect(addedApps(listing).map(\.name) == ["aws"])
    #expect(servicesForThisMac(listing).map(\.id) == ["kubernetes"])
    #expect(service(named: "aws", in: listing)?.id == "aws")
    #expect(service(named: "kubernetes", in: listing)?.id == "kubernetes")
    #expect(appsState(listing) == .on)
    #expect(replacesAnApp("aws", in: listing) && replacesAnApp(" aws ", in: listing))
    #expect(!replacesAnApp("time", in: listing) && !replacesAnApp("kubernetes", in: listing))
}

/// A server of the owner's own named as a service is not that service: it gets none of its fields.
@Test func aServerOfTheOwnersNamedAsAServiceIsNotThatService() {
    let listing = AppListing(
        servers: [app("aws", .connected, .leftOut, service: nil)],
        services: [offered("aws", added: true, phone: false)]
    )
    #expect(service(named: "aws", in: listing) == nil)
    #expect(appsState(listing) == .needsYou)
}

@Test func anAddressIsAWebOneOrACommandThisMacRuns() {
    #expect(isWebAddress("  https://example.com/mcp"))
    #expect(!isWebAddress("npx -y @scope/server"))
    #expect(!isWebAddress("httpd -f x"))
    #expect(signInPage("http://127.0.0.1:9/authorize") != nil)
    #expect(signInPage("file:///etc/hosts") == nil)
}

@Test func whatWasSentIsCutOutOfWhatIsShown() {
    #expect(hiding(["abc", " abcdef "], in: "abcdef then abc") == "••• then •••")
    #expect(hiding(["", " "], in: "a b") == "a b")
}
