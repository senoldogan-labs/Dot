import DotEngine
import XCTest

@testable import DotNext

/// The last chat open comes back on a cold launch (item 3444): the pure decision, and the memory kept on the phone.
final class LastChatTests: XCTestCase {
    private let saved: LastChat = LastChat(mac: "mac.tailnet.ts.net", bot: "dot", thread: "thr_a")

    func testAnOrdinaryLaunchOnTheSameMacOpensTheListedChat() {
        XCTAssertTrue(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .ordinary, seen: .listed))
    }

    func testAPushOrLinkLaunchLeavesItShut() {
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .pushOrLink, seen: .listed))
    }

    func testAHarnessSceneLeavesItShut() {
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .scene, seen: .listed))
    }

    func testAnotherMacLeavesItShut() {
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "other.tailnet.ts.net", launch: .ordinary, seen: .listed))
        XCTAssertFalse(lastChatOpens(saved: saved, mac: nil, launch: .ordinary, seen: .listed))
    }

    func testAChatGoneStaysShutButOneBeyondTheListWindowOpens() {
        // Deleted or hidden: the launch lands on Home. Missing from a list that may hold more is an older chat, and
        // opens (the pre-push review of item 3444: the list shows only the Mac's newest chats).
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .ordinary, seen: .gone))
        XCTAssertTrue(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .ordinary, seen: .beyondWindow))
    }

    func testMissingFromTheListIsGoneOnlyWhenTheListHoldsEveryChat() {
        XCTAssertEqual(lastChatSeen(inList: true, hidden: false, deleted: false, mayHaveMore: true), .listed)
        XCTAssertEqual(lastChatSeen(inList: false, hidden: false, deleted: false, mayHaveMore: true), .beyondWindow)
        XCTAssertEqual(lastChatSeen(inList: false, hidden: false, deleted: false, mayHaveMore: false), .gone)
        XCTAssertEqual(lastChatSeen(inList: true, hidden: true, deleted: false, mayHaveMore: true), .gone)
        XCTAssertEqual(lastChatSeen(inList: false, hidden: false, deleted: true, mayHaveMore: true), .gone)
    }

    func testNothingSavedOpensNothing() {
        XCTAssertFalse(lastChatOpens(saved: nil, mac: "mac.tailnet.ts.net", launch: .ordinary, seen: .listed))
    }

    @MainActor
    func testFailedOrEmptyBotReadOpensTheSavedChatOnlyOnce() {
        for firstRead: Loadable<[AgentSummary]> in [.failed(.unreachable), .loaded([])] {
            let model = AppModel()
            var gate = LastChatGate()
            var opened: [String] = []
            func readStart() {
                let signal = lastChatStartSignal(
                    tab: .chats, sheetOpen: false, otherDestination: false,
                    listRead: true, choice: .dotChat, botsRead: model.botsReadyForStart)
                if gate.take(signal), lastChatOpens(saved: saved, mac: saved.mac, launch: .ordinary, seen: .listed) {
                    opened.append(saved.thread)
                }
            }

            readStart()
            XCTAssertTrue(opened.isEmpty, "The bot read has not finished")
            model.keepAgentsRead(firstRead)
            readStart()
            XCTAssertEqual(opened, [saved.thread], "A failed or empty answer is still an answer")
            model.keepAgentsRead(.loaded([]))
            readStart()
            XCTAssertEqual(opened, [saved.thread], "A refresh must not navigate again")
        }
    }

    func testOwnerNavigationBeforeTheListPreventsALateRestore() {
        for (tab, sheetOpen) in [(HomeTab.tasks, false), (.settings, false), (.chats, true)] {
            var gate = LastChatGate()
            func update(_ root: HomeTab, _ sheet: Bool, listRead: Bool) -> Bool {
                gate.take(lastChatStartSignal(
                    tab: root, sheetOpen: sheet, otherDestination: false,
                    listRead: listRead, choice: .dotChat, botsRead: true))
            }
            XCTAssertFalse(update(.chats, false, listRead: false))
            XCTAssertFalse(update(tab, sheetOpen, listRead: false))
            XCTAssertFalse(update(tab, sheetOpen, listRead: true), "Keep the owner's destination")
            XCTAssertFalse(update(.chats, false, listRead: true), "Returning to Chats must not reopen an old chat")
        }
    }

    @MainActor
    func testAnOfflineSavedActorIsNotTheSyntheticDotOwner() {
        let saved = LastChat(mac: "mac", bot: "scout", thread: "thr_cached")
        let model = AppModel()
        let dot = AgentSummary(record: AppModel.fallbackDot, home: nil, load: nil)
        model.keepAgentsRead(.failed(.unreachable))
        model.keepTeamsRead(.loaded([]))
        func route() -> BotRoute {
            let owner = confirmedLastChatOwner(savedBot: saved.bot, botOwner: dotAgentId, groupOwner: nil,
                                               savedOwnerKnown: false, catalogsComplete: model.canConfirmLastChatOwner)
            return BotRoute(restoring: saved, confirmedOwner: owner)
        }
        let cached = route()
        XCTAssertEqual(cached.bot, "scout")
        XCTAssertEqual(cached.cachedRestoreThread, "thr_cached", "Open the saved thread without substituting Dot")
        model.keepAgentsRead(.loaded([]))
        XCTAssertEqual(route(), cached, "A catalog without Dot cannot prove that Scout was deleted")
        model.keepTeamsRead(.failed(.unreachable))
        model.keepAgentsRead(.loaded([dot]))
        XCTAssertEqual(route(), cached, "The saved actor could be a team whose catalog is unavailable")
        model.keepTeamsRead(.loaded([]))
        XCTAssertEqual(route().bot, dotAgentId, "Only complete catalogs establish that the saved actor is gone")
        XCTAssertNil(route().cachedRestoreThread)
        XCTAssertEqual(cached.bot, saved.bot, "A later refresh cannot change the route already open")
    }

    func testAFailedReadIsMadeAgainWhenTheMacAnswersWhicheverCameFirst() {
        XCTAssertFalse(missesBots(.empty, agents: .failed, teams: .failed), "no Mac to ask yet")
        XCTAssertFalse(missesBots(.live, agents: .waiting, teams: .waiting), "the first reads are on their way")
        XCTAssertTrue(missesBots(.live, agents: .failed, teams: .loaded))
        XCTAssertTrue(missesBots(.live, agents: .loaded, teams: .failed))
        XCTAssertFalse(missesBots(.live, agents: .loaded, teams: .loaded), "the owner is confirmed from here on")
    }

    func testHomeChoicePermanentlyCancelsPendingNavigation() {
        var gate = LastChatGate()
        XCTAssertFalse(gate.take(.waiting))
        gate.ownerNavigated()
        XCTAssertFalse(gate.take(.ready), "Leaving search or a group profile cannot revive a late restore")
    }

    func testARefreshConfirmsTheOwnerWithoutChangingTheSelectedRouteOrThread() {
        let saved = LastChat(mac: "mac", bot: "scout", thread: "thr_cached")
        let selection = BotRoute(restoring: saved, confirmedOwner: nil)
        for confirmed in ["scout", "crew", dotAgentId] {
            var presentation = LastChatPresentation()
            XCTAssertEqual(presentation.route(for: selection), selection)
            presentation.confirm(nil)
            XCTAssertEqual(presentation.route(for: selection).cachedRestoreThread, saved.thread)
            presentation.confirm(confirmed)
            let shown = presentation.route(for: selection)
            XCTAssertEqual(shown.bot, confirmed)
            XCTAssertEqual(shown.thread, selection.thread, "Keep the visible thread, not the bot's current main chat")
            XCTAssertNil(shown.cachedRestoreThread, "Use the confirmed header and chat switch")
            presentation.confirm(nil)
            XCTAssertEqual(presentation.route(for: selection), shown, "A later failed read cannot undo confirmation")
            XCTAssertEqual(selection.bot, "scout", "The navigation selection has not changed")
        }
    }

    func testAChosenTasksStartDoesNotWaitForBotsAndAPendingLinkWins() {
        var gate = LastChatGate()
        XCTAssertTrue(gate.take(lastChatStartSignal(
            tab: .chats, sheetOpen: false, otherDestination: false, listRead: true, choice: .tasks, botsRead: false)))
        XCTAssertEqual(startScreen(choice: .tasks, pendingLink: false, restoringLastChat: false, dotChatExists: false), .tasks)
        var link = LastChatGate()
        XCTAssertFalse(link.take(lastChatStartSignal(
            tab: .chats, sheetOpen: false, otherDestination: true, listRead: true, choice: .tasks, botsRead: false)))
        XCTAssertFalse(link.take(.ready))
    }

    func testTheMemoryRoundTripsAndForgetsOneChat() throws {
        let defaults: UserDefaults = try XCTUnwrap(UserDefaults(suiteName: "LastChatTests"))
        defaults.removePersistentDomain(forName: "LastChatTests")
        XCTAssertNil(LastChatStore.load(defaults))
        LastChatStore.save(saved, defaults)
        XCTAssertEqual(LastChatStore.load(defaults), saved)
        LastChatStore.clear(thread: "thr_other", defaults)
        XCTAssertEqual(LastChatStore.load(defaults), saved, "another chat's deletion keeps the memory")
        LastChatStore.clear(thread: "thr_a", defaults)
        XCTAssertNil(LastChatStore.load(defaults), "the saved chat's deletion forgets it")
        LastChatStore.save(saved, defaults)
        LastChatStore.clear(defaults)
        XCTAssertNil(LastChatStore.load(defaults))
        defaults.removePersistentDomain(forName: "LastChatTests")
    }
}
