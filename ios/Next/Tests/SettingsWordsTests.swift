import DotEngine
import SwiftUI
import XCTest

@testable import DotNext

/// Settings' pure parts (wave N3): the clock's formats, the web view's origin lock and sign-in address, a schedule's
/// line, the tokens' words, the diagnosis report (never the key), and the search index.
final class SettingsWordsTests: XCTestCase {
    private let english: Locale = Locale(identifier: "en_US")

    func testTheClockReadsInTheChosenFormat() throws {
        var calendar: Calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .current
        let date: Date = try XCTUnwrap(calendar.date(from: DateComponents(year: 2026, month: 11, day: 24, hour: 14, minute: 5)))
        XCTAssertEqual(clockWords(date, format: .twentyFour, locale: english), "14:05")
        XCTAssertTrue(clockWords(date, format: .twelve, locale: english).hasPrefix("2:05"), clockWords(date, format: .twelve, locale: english))
        XCTAssertTrue(clockWords(date, format: .twelve, locale: english).contains("PM"))
    }

    /// Item 3552: the theme drawn is the light pick on a light screen and the dark pick on a dark one; with no dark
    /// pick kept (or one this build does not know) a dark screen draws the light pick, and an unknown light pick is
    /// Obsidian, as before.
    func testTheDrawnThemeIsThePickForTheSchemeOnScreen() {
        let same: ThemePicks = ThemePicks(lightRaw: "sepia", darkRaw: nil)
        XCTAssertEqual(same.drawn(scheme: .light), .sepia)
        XCTAssertEqual(same.drawn(scheme: .dark), .sepia, "no dark pick: dark follows light")
        let split: ThemePicks = ThemePicks(lightRaw: "sepia", darkRaw: "nord")
        XCTAssertEqual(split.drawn(scheme: .light), .sepia)
        XCTAssertEqual(split.drawn(scheme: .dark), .nord)
        XCTAssertEqual(ThemePicks(lightRaw: "sepia", darkRaw: "retired").drawn(scheme: .dark), .sepia, "an unknown dark pick reads as same as light")
        XCTAssertEqual(ThemePicks(lightRaw: "retired", darkRaw: nil).drawn(scheme: .light), .obsidian, "an unknown light pick is Obsidian")
        XCTAssertEqual(ThemePicks(lightRaw: "retired", darkRaw: "nord").drawn(scheme: .dark), .nord, "the dark pick stands beside it")
        XCTAssertEqual(ThemePicks(lightRaw: "nord", darkRaw: "nord").dark, .nord, "a kept dark pick equal to the light one is still the dark pick")
    }

    func testOnlyTheMacsOwnOriginLoadsInTheWebView() throws {
        let origin: URL = try XCTUnwrap(URL(string: "https://mac.tail0.ts.net"))
        XCTAssertEqual(decideWebNavigation(url: try XCTUnwrap(URL(string: "https://mac.tail0.ts.net/#/settings/vault")), origin: origin), .allow)
        XCTAssertEqual(decideWebNavigation(url: try XCTUnwrap(URL(string: "https://evil.example/")), origin: origin), .openExternally)
        XCTAssertEqual(decideWebNavigation(url: try XCTUnwrap(URL(string: "http://mac.tail0.ts.net/")), origin: origin), .openExternally, "not the same scheme")
        XCTAssertEqual(decideWebNavigation(url: try XCTUnwrap(URL(string: "javascript:alert(1)")), origin: origin), .block)
        let loopback: URL = try XCTUnwrap(URL(string: "http://127.0.0.1:18765"))
        XCTAssertEqual(decideWebNavigation(url: try XCTUnwrap(URL(string: "http://127.0.0.1:18765/")), origin: loopback), .allow)
        XCTAssertEqual(decideWebNavigation(url: try XCTUnwrap(URL(string: "http://127.0.0.1:9999/")), origin: loopback), .openExternally, "another port")
    }

    func testThePageGetsTheKeyOnTheMacsOriginOnly() throws {
        let origin: URL = try XCTUnwrap(URL(string: "https://mac.tail0.ts.net"))
        let key: String = "phone.0123456789ab." + String(repeating: "A", count: 43)
        XCTAssertEqual(webAddress(origin: origin, route: "/settings/vault").absoluteString, "https://mac.tail0.ts.net/#/settings/vault")
        XCTAssertNil(webAddress(origin: origin, route: "/watch").query(), "the key is never in the address")
        let script: String = keyScript(origin: origin, key: key)
        XCTAssertTrue(script.hasPrefix(#"if (location.origin === "https:\/\/mac.tail0.ts.net")"#) || script.hasPrefix(#"if (location.origin === "https://mac.tail0.ts.net")"#), script)
        XCTAssertTrue(script.contains(#"localStorage.setItem("dot.token", "\#(key)")"#))
        XCTAssertFalse(keyScript(origin: origin, key: "x\"); alert(1); (\"").contains(#"alert(1); (""#), "a quote in a key cannot end the string")
    }

    func testAScheduleSaysPausedFailedOrItsNextRun() {
        let now: Date = Date(timeIntervalSince1970: 1_800_000_000)
        func schedule(enabled: Bool, status: String, failed: Int, ranOnce: Bool) -> ScheduleView {
            ScheduleView(
                record: ScheduleRecord(
                    id: "s", name: "Brief", cron: "0 8 * * *", runAt: nil, goal: "g", mode: "task", enabled: enabled, lastRunAt: now.timeIntervalSince1970 - 3600,
                    nextRunAt: now.timeIntervalSince1970 + 3600, lastStatus: status, options: ScheduleOptions(model: nil, effort: nil, approvals: nil, goalMode: nil, timezone: nil, watch: nil, command: nil),
                    runsFailedInRow: failed, threadId: nil),
                when: "Every day at 08:00", nextLocal: nil, lastLocal: nil, runAtInput: nil, zone: "Europe/Helsinki", agent: nil, lastResult: nil, notes: nil, ranOnce: ranOnce, revision: nil)
        }
        let app: Bundle = Bundle(for: AppBundleAnchor.self)
        func word(_ key: String.LocalizationValue) -> String { String(localized: key, bundle: app) }
        let paused: String = scheduleLine(schedule(enabled: false, status: "done", failed: 0, ranOnce: false), now: now, locale: english)
        XCTAssertTrue(paused.contains(word("Paused")), paused)
        XCTAssertTrue(paused.contains("1 hour ago"), "the last run, relative to the given now: \(paused)")
        XCTAssertFalse(paused.contains("in 1 hour"), "a paused one has no next run")
        let failed: String = scheduleLine(schedule(enabled: true, status: "failed", failed: 3, ranOnce: false), now: now, locale: english)
        XCTAssertTrue(failed.contains(word("Failed \(3) times in a row")), failed)
        let next: String = scheduleLine(schedule(enabled: true, status: "done", failed: 0, ranOnce: false), now: now, locale: english)
        let once: String = scheduleLine(schedule(enabled: false, status: "done", failed: 0, ranOnce: true), now: now, locale: english)
        XCTAssertTrue(once.contains(word("Ran once")) && !once.contains(word("Paused")), "nobody paused it: \(once)")
        XCTAssertTrue(next.hasPrefix(word("Every day at \("08:00")") + " · ") && next.contains("in 1 hour"), next)
        // Item 3626: Tasks says one thing of each, so its rows stay one line long.
        func short(enabled: Bool, status: String, failed: Int) -> String {
            scheduleTasksLine(schedule(enabled: enabled, status: status, failed: failed, ranOnce: false), now: now, locale: english)
        }
        XCTAssertEqual(short(enabled: true, status: "failed", failed: 3), word("Failed \(3) times in a row"))
        XCTAssertEqual(short(enabled: true, status: "done", failed: 0), word("Next start: \("in 1 hour")"))
        XCTAssertEqual(short(enabled: false, status: "done", failed: 0), word("Paused"))
        XCTAssertEqual(short(enabled: false, status: "failed", failed: 3), word("Failed \(3) times in a row"), "its switch shows the pause")
    }

    /// Item 3662: a save refused because the schedule changed meanwhile says so in the owner's language, by the Mac's words.
    func testAnEditOverANewerOneSaysWhatToDo() {
        let refused: SettingsFailure = settingsFailure(
            .status(path: "/api/schedules/s", code: 409, body: #"{"message":"this schedule was changed meanwhile; read it again before you change it","context":{}}"#))
        XCTAssertNotEqual(scheduleEditFailure(refused), refused)
        XCTAssertEqual(scheduleEditFailure(.other("no room")), .other("no room"))
    }

    /// Item 3695: Add waits for an https address with a server in it, and no first letter is called wrong.
    func testAnAppIsAddedOnlyAtAnHttpsAddressWithAServer() {
        for typed in ["", " ", "h", "https:", "https://"] { XCTAssertEqual(appAddress(typed), .unfinished, typed) }
        for typed in ["http://x", "example.com", "https:///mcp", "https://my app.com", "ftp://example.com"] { XCTAssertEqual(appAddress(typed), .wrong, typed) }
        for typed in ["https://example.com", " https://mcp.example.com:8443/mcp?a=1 "] { XCTAssertEqual(appAddress(typed), .good, typed) }
    }

    /// Item 3720: a time that started no task and a task cut off read as failures on the row and in the History.
    func testAScheduleThatDidNotDoItsWorkReadsAsFailed() {
        let now: Date = Date(timeIntervalSince1970: 1_800_000_000)
        let app: Bundle = Bundle(for: AppBundleAnchor.self)
        func word(_ key: String.LocalizationValue) -> String { String(localized: key, bundle: app) }
        func line(_ status: String, failed: Int) -> String {
            scheduleLine(
                ScheduleView(
                    record: ScheduleRecord(
                        id: "s", name: "Brief", cron: "0 8 * * *", runAt: nil, goal: "g", mode: "task", enabled: true, lastRunAt: now.timeIntervalSince1970 - 3600,
                        nextRunAt: now.timeIntervalSince1970 + 3600, lastStatus: status, options: ScheduleOptions(model: nil, effort: nil, approvals: nil, goalMode: nil, timezone: nil, watch: nil, command: nil),
                        runsFailedInRow: failed, threadId: nil),
                    when: "Every day at 08:00", nextLocal: nil, lastLocal: nil, runAtInput: nil, zone: "Europe/Helsinki", agent: nil, lastResult: nil, notes: nil, ranOnce: nil, revision: nil),
                now: now, locale: english)
        }
        for status in ["failed to fire: no zone", "failed to start: no model"] {
            XCTAssertTrue(line(status, failed: 3).contains(word("Last attempt failed")), line(status, failed: 3))
        }
        XCTAssertTrue(line("interrupted", failed: 2).contains(word("Failed \(2) times in a row")), line("interrupted", failed: 2))
        XCTAssertFalse(line("skipped: Scout is paused", failed: 0).contains(word("Last attempt failed")), "a skip is no failure")
        XCTAssertEqual(historyFailureWords("failed to fire: no zone"), word("Its last attempt could not start: \("no zone")"))
        XCTAssertEqual(historyFailureWords("interrupted"), word("Its last attempt was cut off before it finished."))
        XCTAssertNil(historyFailureWords("failed"), "its failed task is in the list")
        XCTAssertNil(historyFailureWords("done"))
        // Item 3732: the row says a switch-off and a task not tried again, whatever the schedule's notices.
        let why: String = "its agent was deleted"
        XCTAssertEqual(scheduleStoppedWords("switched off: its last 3 tasks failed"), word("Switched off after \(3) failed tasks in a row"))
        XCTAssertEqual(scheduleNoteWords("skipped: the previous task was still going"), word("Skipped: its previous task was still going"))
        XCTAssertEqual(scheduleNoteWords("skipped: the emergency stop is engaged"), word("Skipped: the emergency stop was on"))
        XCTAssertEqual(scheduleNoteWords("skipped: Scout is paused"), word("Skipped: \("Scout") was paused"))
        XCTAssertEqual(scheduleNoteWords("skipped: its check failed: exit 1"), word("Skipped: \("its check failed: exit 1")"))
        XCTAssertEqual(scheduleNoteWords("not tried again: \(why)"), word("Not tried again: \(why)"))
        XCTAssertTrue(line("switched off: \(why)", failed: 3).contains(word("Switched off: \(why)")), line("switched off: \(why)", failed: 3))
        XCTAssertTrue(line("not tried again: \(why)", failed: 1).contains(word("Not tried again: \(why)")), line("not tried again: \(why)", failed: 1))
    }

    /// Item 3475: while the Mac's schedule defaults are still being read, a run choice's Default row claims neither a
    /// value nor that the value is unavailable; only a failed read (or a Mac that names none) says unavailable.
    func testAScheduleDefaultRowSaysUnavailableOnlyOnceTheReadFailed() {
        XCTAssertEqual(scheduleDefaultWords(nil, status: .loading), "Use Mac setting")
        XCTAssertEqual(scheduleDefaultWords(nil, status: .failed(.unreachable)), "Use Mac setting (value unavailable)")
        XCTAssertEqual(scheduleDefaultWords("The last task", status: .loading), "Default (The last task)")
    }

    func testARhythmReadsAsTheWebSaysIt() {
        let app: Bundle = Bundle(for: AppBundleAnchor.self)
        func word(_ key: String.LocalizationValue) -> String { String(localized: key, bundle: app) }
        XCTAssertEqual(rhythmWords(cron: "30 7 * * *", runAt: nil, locale: english), word("Every day at \("07:30")"))
        XCTAssertEqual(rhythmWords(cron: "0 */2 * * *", runAt: nil, locale: english), word("Every \(2) hours"))
        XCTAssertEqual(rhythmWords(cron: "*/15 * * * *", runAt: nil, locale: english), word("Every \(15) minutes"))
        XCTAssertEqual(rhythmWords(cron: "30 9 * * 1-5", runAt: nil, locale: english), word("Weekdays at \("09:30")"))
        XCTAssertEqual(rhythmWords(cron: "0 9 * * 1", runAt: nil, locale: english), word("Every \("Monday") at \("09:00")"))
        XCTAssertEqual(rhythmWords(cron: "30 18 * * 5,1,3", runAt: nil, locale: english), word("\("Mon, Wed, Fri") at \("18:30")"))
        XCTAssertEqual(rhythmWords(cron: "0 8,20 * * *", runAt: nil, locale: english), word("Every day at \("08:00, 20:00")"))
        XCTAssertNil(rhythmWords(cron: "0 9 1 * *", runAt: nil, locale: english), "a day of the month has no words: the daemon's stand")
        XCTAssertNil(rhythmWords(cron: nil, runAt: nil, locale: english))
    }

    func testTokensReadAsTheWebSaysThem() {
        XCTAssertEqual(tokenWords(500_000_000, locale: english), "500M")
        XCTAssertEqual(tokenWords(4_000_000_000, locale: english), "4,000M")
        XCTAssertEqual(tokenWords(2_300_000, locale: english), "2.3M")
        XCTAssertEqual(tokenWords(45_000, locale: english), "45k")
    }

    func testTheReportNamesTheFailingHopAndNeverTheKey() {
        let probe: DiagnosisProbe = DiagnosisProbe(link: .up, health: .transport(code: -1003, millis: 30), status: .notRun, proof: .notRun)
        let run: DiagnosisRun = DiagnosisRun(probe: probe, diagnosis: diagnose(probe), trace: "ABCDEFGHIJ", at: Date(timeIntervalSince1970: 0))
        let report: String = diagnosisReport(run, host: "mac.tail0.ts.net", appVersion: "0.1 (1)", system: "iOS 27.2")
        XCTAssertTrue(report.contains("trace: ABCDEFGHIJ"))
        XCTAssertTrue(report.contains("- tailnet: FAILED"))
        XCTAssertTrue(report.contains("- key: not reached"))
        XCTAssertFalse(report.contains("phone."), "no key in the report")
    }

    func testTheSearchIndexFindsRulesByApprovalsAndMaintenanceByResume() {
        let index: [(SettingsEntry, SettingsPage)] = settingsIndex(developerMode: true)
        let ids: (String) -> [String] = { query in searchSettings(query, in: index.map(\.0)).map(\.id) }
        XCTAssertEqual(ids("approvals").first, "rules")
        XCTAssertEqual(ids("resume"), ["maintenance"])
        XCTAssertEqual(ids("name"), ["profile"])
        XCTAssertEqual(ids("timestamps"), ["general"])
        // Every setting is on the phone too (owner's decision of 2026-11-29, items 2205-2214, which replaced PLAN §26).
        XCTAssertEqual(ids("imessage"), ["channels"])
        XCTAssertEqual(ids("sandbox"), ["rules"])
        XCTAssertEqual(ids("engine").first, "web-search")
        XCTAssertEqual(ids("screenshot"), ["snapshots"])
        XCTAssertEqual(ids("licences"), ["licences"])
        XCTAssertEqual(Set(index.map(\.0.id)).count, index.count, "every entry has its own id")
        XCTAssertEqual(ids("passwords").first, "vault", "item 2118")
        // The retired page stays out of search, but importing remains discoverable.
        XCTAssertEqual(ids("skills"), ["skills-elsewhere"])
        XCTAssertEqual(index.first { $0.0.id == "skills-elsewhere" }?.1, .skillsElsewhere)
    }

    private func sectionWord(_ key: String.LocalizationValue) -> String {
        String(localized: key, bundle: Bundle(for: AppBundleAnchor.self))
    }

    func testRoutineSearchReturnsToScheduledTasks() {
        let index: [(SettingsEntry, SettingsPage)] = settingsIndex(developerMode: false)
        for (query, page) in [("unscheduled", SettingsPage.unscheduled)] {
            let first: SettingsEntry? = searchSettings(query, in: index.map(\.0)).first
            XCTAssertEqual(index.first { $0.0.id == first?.id }?.1, page, query)
            XCTAssertEqual(first?.path, sectionWord("Bots"))
            XCTAssertTrue(searchSettings("scheduled tasks unscheduled", in: index.map(\.0)).contains { $0.id == first?.id })
            XCTAssertEqual(settingsTrail(page), [.schedules, page])
        }
    }

    func testPluginSearchOpensOneConnectAppsResult() {
        let index: [(SettingsEntry, SettingsPage)] = settingsIndex(developerMode: true)
        for query in ["plugins", "install extensions", "plugins revert"] {
            let hits: [SettingsEntry] = searchSettings(query, in: index.map(\.0))
            XCTAssertEqual(hits.map(\.id), ["connect-apps"], query)
            XCTAssertEqual(index.first { $0.0.id == hits.first?.id }?.1, .connectApps, query)
        }
    }

    /// Item 3020: with developer mode off, Maintenance is not found by the words of the pages it does not list.
    func testMaintenanceIsNotFoundByTheTechnicalWordsWhileDeveloperModeIsOff() {
        let on: [SettingsEntry] = settingsIndex(developerMode: true).map(\.0)
        let off: [SettingsEntry] = settingsIndex(developerMode: false).map(\.0)
        for word in ["battery", "hangs", "crashes", "performance", "versions"] {
            XCTAssertTrue(searchSettings(word, in: on).contains { $0.id == "maintenance" }, "\(word) finds Maintenance on")
            XCTAssertFalse(searchSettings(word, in: off).contains { $0.id == "maintenance" }, "\(word) leaves Maintenance off")
        }
        XCTAssertEqual(searchSettings("resume", in: off).map(\.id), ["maintenance"])
    }

    /// Access has no section header. Its name is still searchable, and Back follows the same trail.
    func testThePagesAccessHoldsAreFoundUnderAccess() {
        let index: [(SettingsEntry, SettingsPage)] = settingsIndex(developerMode: true)
        let held: [String] = ["rules", "memory", "vault", "browser"]
        for id in held {
            let found: (SettingsEntry, SettingsPage)? = index.first { $0.0.id == id }
            XCTAssertEqual(found?.0.path, "", id)
            XCTAssertEqual(found.map { settingsTrail($0.1) }, found.map { [.access, $0.1] }, id)
        }
        for query in ["access", sectionWord("Access")] {
            let hits = Set(searchSettings(query, in: index.map(\.0)).map(\.id))
            XCTAssertTrue(Set(held + ["access"]).isSubset(of: hits), query)
        }
        XCTAssertEqual(settingsTrail(.keys), [.keys])
        XCTAssertEqual(settingsTrail(.access), [.access])
        XCTAssertEqual(searchSettings("chrome", in: index.map(\.0)).first?.id, "browser")
    }

    func testSearchResultsNameTheirRootSection() {
        let sections: [String: Set<String>] = [
            sectionWord("General"): ["notifications", "appearance", "chat", "voice", "general"],
            sectionWord("Connections"): ["connect-apps", "channels", "keys", "web-search"],
            sectionWord("Bots"): ["schedules", "skills-elsewhere", "agents", "unscheduled"],
            sectionWord("Devices"): ["mac"],
            sectionWord("System"): ["maintenance", "backups", "system", "problems", "snapshots", "speed", "licences"],
        ]
        for developerMode in [false, true] {
            let entries = settingsIndex(developerMode: developerMode).filter { listsPage($0.1, developerMode: developerMode) }.map(\.0)
            XCTAssertEqual(searchSettings("channels", in: entries).first?.path, sectionWord("Connections"))
            XCTAssertEqual(Set(entries.map(\.path)).subtracting([""]), Set(sections.keys))
            for (section, ids) in sections {
                let visible = developerMode ? ids : ids.subtracting(["system", "speed", "problems"])
                XCTAssertEqual(Set(entries.filter { $0.path == section }.map(\.id)), visible, section)
            }
        }
    }

    func testDevicesSearchOpensStraightFromSettings() {
        let index: [(SettingsEntry, SettingsPage)] = settingsIndex(developerMode: false)
        let devices = index.filter { $0.1 == .mac }
        XCTAssertEqual(devices.map(\.0.id), ["mac"])
        XCTAssertEqual(devices.first?.0.path, sectionWord("Devices"))
        XCTAssertEqual(settingsTrail(.mac), [.mac])
        XCTAssertTrue(searchSettings("devices", in: index.map(\.0)).contains { $0.id == "mac" })
    }

    /// Item 2118: a vault item's row says what the web's row says, and never more than the daemon listed.
    func testAVaultRowSaysWhatTheWebsRowSays() {
        func item(_ kind: VaultKind, label: String, username: String?, brand: String?, nickname: String?, fields: [String: String]) -> VaultItem {
            VaultItem(id: "v", kind: kind, label: label, website: nil, username: username, brand: brand, last4: "4242", nickname: nickname, fields: fields, createdAt: 0, updatedAt: 0)
        }
        XCTAssertEqual(vaultRowWords(item(.login, label: "github.com", username: nil, brand: nil, nickname: nil, fields: [:])).sub, "No username")
        let travel: (title: String, sub: String) = vaultRowWords(item(.card, label: "Travel", username: nil, brand: "visa", nickname: "Travel", fields: [:]))
        XCTAssertEqual(travel.title, "Travel")
        XCTAssertEqual(travel.sub, "Visa •••• 4242")
        XCTAssertEqual(vaultRowWords(item(.card, label: "x", username: nil, brand: "amex", nickname: nil, fields: [:])).title, "American Express •••• 4242")
        let home: VaultItem = item(.contact, label: "Home", username: nil, brand: nil, nickname: nil, fields: ["email": "a@b.fi", "city": "Oulu", "name": "Ş D", "country": "Finland"])
        XCTAssertEqual(vaultRowWords(home).sub, "Ş D · Oulu · Finland", "the first three details in the form's order")
    }

    func testTheResultsOfTasksSayWhatEndedDoneWhatAVerifiedResultCostAndWhatQuietRunsSaved() {
        let locale: Locale = Locale(identifier: "en_US")
        let cost: CostEstimate = CostEstimate(usd: 0.3, pricedUsd: 0.3, unknownModels: [], planModels: [], pricesAt: 1)
        let week: RunResults = RunResults(scheduleId: nil, runs: 4, verified: 3, tokens: 3_000_000, quiet: 2, savedTokens: 1_500_000, cost: cost)
        XCTAssertEqual(resultsWords(week, locale: locale), "3 of 4 tasks done · A verified result: 1M word pieces, ~$0.10 · 2 scheduled checks with no changes, ~1.5M word pieces saved")
        let none: RunResults = RunResults(scheduleId: nil, runs: 0, verified: 0, tokens: 0, quiet: 0, savedTokens: 0, cost: nil)
        XCTAssertEqual(resultsWords(none, locale: locale), "No task ended")
        XCTAssertEqual(perResultCost(CostEstimate(usd: 0, pricedUsd: 0, unknownModels: [], planModels: ["claude_code:opus"], pricesAt: 1), verified: 2), "on a plan")
        XCTAssertEqual(perResultCost(CostEstimate(usd: nil, pricedUsd: 0, unknownModels: ["?"], planModels: [], pricesAt: 1), verified: 2), "cost unknown")
        XCTAssertEqual(watchedSources(" https://a.example/x \n\nmail\n"), ["https://a.example/x", "mail"])
    }

    /// Item 3765: the phone was sent how full the Claude plan is and never said it.
    func testAWindowOfTheClaudePlanSaysHowFullItIsAndWhenItResets() {
        let locale: Locale = Locale(identifier: "en_US")
        let now: Date = Calendar.current.startOfDay(for: Date(timeIntervalSince1970: 1_798_000_000)).addingTimeInterval(9 * 3600)
        func words(_ kind: String, _ status: String, _ used: Double?, resetsIn: TimeInterval?) -> PlanWindowWords {
            planWindowWords(
                UsageWindow(kind: kind, status: status, utilization: used, resetsAt: resetsIn.map { now.timeIntervalSince1970 + $0 }), now: now, format: .twentyFour,
                locale: locale)
        }
        XCTAssertEqual(words("five_hour", "allowed", 0.624, resetsIn: 5400), PlanWindowWords(title: "5 hours", used: "62% used", line: "Resets: 10:30", share: 0.624))
        let week: PlanWindowWords = words("seven_day", "rejected", 1.2, resetsIn: 3 * 86400)
        XCTAssertEqual(week.used, "100% used")
        XCTAssertTrue(week.line?.hasPrefix("Tasks on the plan cannot run until it resets. Resets: ") == true && week.line?.hasSuffix(" 09:00") == true, week.line ?? "")
        XCTAssertEqual(words("five_hour", "allowed", 0.9, resetsIn: -60), PlanWindowWords(title: "5 hours", used: nil, line: "It has reset since then.", share: nil))
        XCTAssertEqual(words("seven_day_haiku", "allowed", nil, resetsIn: nil), PlanWindowWords(title: "seven day haiku", used: "Not known", line: nil, share: nil))
    }

    func testAnOfferToWatchASourceSaysWhatTheRunsFoundAndWhatItWouldRead() {
        let mail: IdleSchedule = IdleSchedule(scheduleId: "sch_1", name: "Inbox check", quiet: 5, looked: 6, sources: ["mail"], kind: "mail")
        XCTAssertEqual(idleOfferWords(mail), "This routine found nothing new in 5 of its last 6 tasks; run it only when something changes?")
        XCTAssertTrue(idleSourceWords(mail).contains("inboxes of the mail accounts signed in"))
        let pages: IdleSchedule = IdleSchedule(
            scheduleId: "sch_3", name: "Jobs", quiet: 4, looked: 6, sources: ["https://example.com/jobs.rss", "https://example.com/b"], kind: "page")
        XCTAssertEqual(
            idleSourceWords(pages), "Each time, Dot first reads, with no model: https://example.com/jobs.rss, https://example.com/b. It runs only when something there changed.")
    }

    /// Item 3393: quick-doctor filtering keeps required failures ahead of optional warnings, omits passing rows, and
    /// formats the check timestamp in the chosen clock format and language.
    func testQuickDoctorKeepsFailuresAndWarningsAndFormatsCheckedTime() throws {
        let decoded: [SystemCheck] = try JSONDecoder().decode(
            [SystemCheck].self,
            from: Data(
                #"""
                [
                  {"name":"chrome","ok":true,"required":true,"detail":"Chrome is installed."},
                  {"name":"mcp","ok":true,"required":false,"detail":"No servers configured."},
                  {"name":"backups","ok":false,"required":false,"detail":"No backup yet."},
                  {"name":"main","ok":false,"required":true,"detail":"Main model key is missing."}
                ]
                """#.utf8))
        let shown: [SystemCheck] = quickDoctorFailures(decoded)
        XCTAssertEqual(shown.map(\.name), ["main", "backups"])
        XCTAssertEqual(shown.map(\.required), [true, false])
        XCTAssertTrue(quickDoctorFailures(decoded.filter(\.ok)).isEmpty)

        var calendar: Calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .current
        let date: Date = try XCTUnwrap(calendar.date(from: DateComponents(year: 2026, month: 12, day: 17, hour: 14, minute: 5)))
        XCTAssertEqual(quickDoctorCheckedWords(date, format: .twentyFour, locale: english), "Checked at 14:05")
        let twelve: String = quickDoctorCheckedWords(date, format: .twelve, locale: english)
        XCTAssertTrue(twelve.hasPrefix("Checked at 2:05") && twelve.contains("PM"), twelve)
        XCTAssertEqual(quickDoctorCheckedWords(date, format: .twentyFour, locale: Locale(identifier: "tr")), "14:05 saatinde denetlendi")
    }

    func testMaintenanceLabelsVersionsUpdaterPinsAndMacInstallBoundary() {
        let updates = UpdatesView(
            appVersion: "0.2.0", checkedAt: 1_800_000_000, policy: UpdaterPolicy(auto: true, time: "04:30"),
            programs: [ProgramUpdate(id: "claude_code", name: "Claude Code", state: "newer", pending: true)],
            pinned: [PinnedUpdate(name: "a", pinned: "1", newest: "2", pending: true)]
                + (1...4).map { PinnedUpdate(name: "p\($0)", pinned: "1", newest: "1", pending: false) })
        let rows = maintenanceUpdateRows(
            dotVersion: "0.2.0", appVersion: "0.1.0 (1)", freshness: maintenanceFreshness(updates, restartWaiting: true),
            now: Date(timeIntervalSince1970: 1_800_003_600), locale: english)
        XCTAssertEqual(rows.map(\.id), ["dotVersion", "appVersion", "programUpdater", "pinnedPackages"])
        XCTAssertEqual(Set(rows.map(\.title)).count, 4, "versions, updater schedule and pins have distinct labels")
        XCTAssertTrue(rows[0].detail == "0.2.0" && rows[0].description?.contains("idle") == true)
        XCTAssertTrue(rows[2].detail == "04:30" && rows[2].description?.contains("Claude Code") == true && rows[2].description?.contains("1 hour ago") == true)
        XCTAssertEqual(rows[3].detail, "1 of 5 newer")
        XCTAssertTrue(maintenanceUpdateInstallWords(english).contains("Mac"))
        let plain = maintenanceVisibleRows(rows, developerMode: false)
        XCTAssertEqual(plain.map(\.id), ["programUpdater", "pinnedPackages"], "developer mode off leaves out the versions")
        XCTAssertTrue(plain[0].description?.hasPrefix(rows[0].description ?? "-") == true, "the restart-waiting note stays in sight")
        XCTAssertEqual(maintenanceVisibleRows(rows, developerMode: true), rows)
        let quiet = maintenanceUpdateRows(
            dotVersion: "0.2.0", appVersion: "0.1.0 (1)",
            freshness: maintenanceFreshness(UpdatesView(
                appVersion: "0.2.0", checkedAt: 1_800_000_000, policy: UpdaterPolicy(auto: true, time: "04:30"),
                programs: [], pinned: (1...5).map { PinnedUpdate(name: "p\($0)", pinned: "1", newest: "1", pending: false) })),
            now: Date(timeIntervalSince1970: 1_800_003_600), locale: english)
        XCTAssertEqual(maintenanceVisibleRows(quiet, developerMode: false)[0], quiet[2], "no restart note leaves the updater row as it was")
    }
}
