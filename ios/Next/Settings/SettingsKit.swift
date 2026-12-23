import DotEngine
import SwiftUI
import UIKit

/// A page of Settings, pushed on its stack (iPhone) or shown in the detail (iPad).
enum SettingsPage: Hashable, Sendable {
    /// What Dot can reach, in plain words (item 2623).
    case access
    case mac
    case notifications
    case profile
    case general
    case appearance
    case chat
    case voice
    case schedules
    /// What Dot keeps for the owner with no trigger, and who wrote it, read-only (item 2851).
    case unscheduled
    /// The pages the owner saved from a chat, and one of them with its revisions by the saved output's id (item 2870).
    case saved
    case savedOutput(String)
    case rules
    case memory
    case memoryTrash
    case vault
    case agents
    case system
    case usage
    case backups
    case maintenance
    case problems
    case keys
    case key(String)
    /// iMessage and progress messages (item 2208).
    case channels
    /// The engines web_search asks and their keys (item 2210).
    case webSearch
    /// The skills and connected apps of the Mac's other agents (item 2212).
    case skillsElsewhere
    /// Snapshots of a Mac window (item 2213).
    case snapshots
    /// How long Dot's work takes (item 2214).
    case speed
    /// The licences of what Dot uses (item 2214).
    case licences
    /// The Connect apps sheet (item 1862): a search result that opens it, never pushed.
    case connectApps
    /// The plugins Dot reads, under Access (item 2649).
    case plugins
    /// One gallery plugin's own page, pushed from the list (item 3614).
    case plugin(String)
    /// The Chrome Dot works in, under Access (item 2649).
    case browser
}

/// The pages that stand under Access alone (item 2649, the owner's ask of 2026-12-05: one place per job): Access's rows
/// open them, and Settings' list no longer has rows of its own for them. Devices now stands in Settings itself.
let accessPages: Set<SettingsPage> = [.plugins, .memory, .rules, .vault, .browser]

/// Search opens the same stack as tapping the rows so Back returns to the containing page.
func settingsTrail(_ page: SettingsPage) -> [SettingsPage] {
    if accessPages.contains(page) { return [.access, page] }
    if ScheduleLink.links.contains(where: { $0.page == page }) { return [.schedules, page] }
    return [page]
}

/// What a page read from the Mac: still on its way, there, or why not.
enum Loadable<Value: Sendable>: Sendable {
    case loading
    case loaded(Value)
    case failed(SettingsFailure)

    var value: Value? {
        if case .loaded(let value) = self { return value }
        return nil
    }
}

extension AppModel {
    /// The daemon Settings reads: the paired Mac's, or (debug builds) a fixture's.
    var settingsAPI: DaemonAPI? {
        if let engine { return engine.api }
        return fixtureAPI
    }

    /// The number on the app's icon, how many chats wait, while the list is the Mac's own; `nil` leaves it as it is.
    var iconCount: Int? { settingsAPI != nil && list.freshness == .live ? list.needsYou : nil }

    /// Takes developer mode as the Mac says it in `assistant` (item 3020); a Mac before the setting says nothing, and the
    /// phone's copy stays.
    func keep(_ assistant: AssistantView) {
        if let on = assistant.developerMode, on != developerMode { developerMode = on }
    }

    /// Reads developer mode from the Mac (item 3020): at the start and whenever Settings reads the names.
    func readDeveloperMode() async {
        _ = await readAssistant()
    }

    /// Reads Dot's names and settings and keeps developer mode of them, unless a later read has kept it already (item
    /// 3742). The answer is the page's own either way.
    func readAssistant() async -> Loadable<AssistantView> {
        let asked: UUID = pairedEpoch
        let turn: Int = readOrder.begin()
        let answer: Loadable<AssistantView> = await read { api throws(DaemonRequestError) in try await api.assistant() }
        guard asked == pairedEpoch else { return .loading }
        if let assistant = answer.value, readOrder.isNewest(turn, of: .assistant) {
            readOrder.take(turn, of: .assistant)
            keep(assistant)
        }
        return answer
    }

    /// A read whose answer is kept in the app's own state: `.loading` when the phone let the Mac go while it was on its
    /// way (item 3738), so nothing of that Mac is kept for the next, and when a later read of the same thing has answered
    /// (item 3742), so what was true before does not come back.
    func readPaired<Value: Sendable>(_ kept: KeptRead, _ call: (DaemonAPI) async throws(DaemonRequestError) -> Value) async -> Loadable<Value> {
        let asked: UUID = pairedEpoch
        let turn: Int = readOrder.begin()
        let answer: Loadable<Value> = await read(call)
        guard asked == pairedEpoch, readOrder.isNewest(turn, of: kept) else { return .loading }
        // A read that failed brought nothing, so an earlier one still under way may.
        if answer.value != nil { readOrder.take(turn, of: kept) }
        return answer
    }

    /// One read of a settings page.
    func read<Value: Sendable>(_ call: (DaemonAPI) async throws(DaemonRequestError) -> Value) async -> Loadable<Value> {
        guard let api: DaemonAPI = settingsAPI else { return .failed(.unreachable) }
        do throws(DaemonRequestError) {
            return .loaded(try await call(api))
        } catch {
            logger.warning("a settings read failed error=\(String(describing: error), privacy: .public)")
            return .failed(settingsFailure(error))
        }
    }

    /// One write of a settings page: the new value, or why not (the page puts the old value back).
    func write<Value: Sendable>(_ call: (DaemonAPI) async throws(DaemonRequestError) -> Value) async -> Result<Value, SettingsFailureBox> {
        guard let api: DaemonAPI = settingsAPI else { return .failure(SettingsFailureBox(failure: .unreachable)) }
        do throws(DaemonRequestError) {
            return .success(try await call(api))
        } catch {
            logger.warning("a settings write failed error=\(String(describing: error), privacy: .public)")
            return .failure(SettingsFailureBox(failure: settingsFailure(error)))
        }
    }
}

/// A `SettingsFailure` as an `Error`, for a `Result`.
struct SettingsFailureBox: Error, Equatable {
    let failure: SettingsFailure
}

/// The words of a failure (STATES-TEMPLATE.md rows 8-13). A refusal's words are the Mac's own, which say where the
/// thing is done when there is a place.
func failureWords(_ failure: SettingsFailure) -> String {
    switch failure {
    case .unreachable:
        String(localized: "Your Mac could not be reached.", comment: "Settings: a read or write got no answer from the Mac")
    case .keyRefused:
        String(localized: "Your Mac refused this phone's key. Pair again.", comment: "Settings: 401, the phone's key is no longer taken")
    case .notForAPhone(let words):
        String(
            localized: "Your Mac does not take this from a phone (\(words)).",
            comment: "Settings: the daemon refused a phone's key; the argument is its words")
    case .faceNotTrusted:
        faceNotTrustedWords()
    case .daemonTooOld:
        String(localized: "Update Dot on your Mac: this page needs a newer Dot.", comment: "Settings: the Mac's Dot lacks this page's route")
    case .notYourDot:
        String(localized: "This address did not prove it holds this phone's key. Pair again if this phone was removed.", comment: "The saved address did not prove it holds this phone's key: it moved, or the Mac removed this phone")
    case .notDotsAnswer:
        String(
            localized: "Something answered at your Mac's address, but not as Dot does: a proxy or a sign-in page may be in the way.",
            comment: "Settings: the address answered the key's proof with neither a proof nor a refusal")
    case .unreadable(let path):
        String(
            localized: "Your Mac answered with what this app cannot read (\(path)). Update Dot on the Mac or this app.",
            comment: "Settings: the daemon's answer did not decode; the argument is the route")
    case .other(let words):
        String(localized: "That did not work: \(words)", comment: "Settings: a read or write failed; the argument is the daemon's words")
    }
}

/// The owner's words for a call the address's proof stopped (item 2957), or `nil` for any other failure: the error's
/// `detail` is empty for it, and its `description` is the log's English.
func proofWords(_ error: DaemonRequestError) -> String? {
    switch error {
    case .unproven:
        String(
            localized: "This address did not prove it holds this phone's key. Pair again if this phone was removed.",
            comment: "The saved address did not prove it holds this phone's key: it moved, or the Mac removed this phone")
    case .daemonTooOld:
        String(localized: "Update Dot on your Mac", comment: "Chat subtitle: the Mac runs a Dot too old for this app")
    default: nil
    }
}

/// A failure in a page: the notice and what can be done about it.
struct FailureBanner: View {
    let failure: SettingsFailure
    let retry: (() -> Void)?
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.openDiagnosis) private var openDiagnosis: (() -> Void)?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.s) {
            Notice(tone: .failure, message: failureWords(failure), dismiss: nil)
            HStack(spacing: Space.s) {
                switch failure {
                case .unreachable, .notDotsAnswer:
                    let diagnose: Text = Text(String(localized: "Diagnose", comment: "Settings: opens the connection's diagnosis"))
                    Group {
                        if let openDiagnosis { Button(action: openDiagnosis) { diagnose } } else { NavigationLink(value: SettingsPage.mac) { diagnose } }
                    }
                    .buttonStyle(SecondaryButtonStyle())
                    if let retry { retryButton(retry) }
                case .keyRefused, .notYourDot:
                    Button(String(localized: "Pair again", comment: "Settings: forgets the refused key and opens pairing")) { Task { await model.forget() } }
                        .buttonStyle(SecondaryButtonStyle())
                case .notForAPhone:
                    Button(String(localized: "Copy instructions", comment: "Settings: copies where to do a refused thing on the Mac")) {
                        UIPasteboard.general.string = failureWords(failure)
                    }
                    .buttonStyle(SecondaryButtonStyle())
                case .daemonTooOld, .faceNotTrusted:
                    EmptyView()
                case .unreadable:
                    if let retry { retryButton(retry) }
                case .other:
                    if let retry { retryButton(retry) }
                }
            }
        }
    }

    private func retryButton(_ retry: @escaping () -> Void) -> some View {
        Button(String(localized: "Try again", comment: "Settings: repeats a read or write that failed"), action: retry).buttonStyle(SecondaryButtonStyle())
    }
}

extension EnvironmentValues {
    /// Only opted-in destination builders read this. It never changes the chrome of a root by itself.
    @Entry var clearNestedPushes: Bool = false
    /// Opens the connection's page of Settings from a failure on a page whose stack has no page of Settings to push.
    @Entry var openDiagnosis: (() -> Void)?
}

extension View {
    /// The bar of a pushed page is the page's own ground, whatever scrolls it (item 3700): no words stand behind the
    /// title, the back button or the clock. The system's edge is lighter than the ground and showed as a band.
    /// The floating bar's inset on the stack does not reach a pushed page, so the page makes room for it here
    /// (item 3893); where no bar stands this adds nothing.
    @ViewBuilder func pushedPageChrome(_ pushed: Bool) -> some View {
        if pushed {
            self
                .clearHomeBarOnPushedPage()
                .environment(\.clearNestedPushes, true)
                .scrollEdgeEffectHidden(true, for: .top)
                .toolbarBackground(Tone.ground, for: .navigationBar)
                .toolbarBackgroundVisibility(.visible, for: .navigationBar)
        } else {
            self
        }
    }
}

/// A page of grouped sections on the ground, as every Settings page is drawn.
struct SettingsScroll<Content: View>: View {
    let title: String
    /// Opens scrolled to its end (the new-schedule and chat-reactions scenes, items 3563 and 3566); every other page
    /// opens at its top.
    var opensAtEnd: Bool = false
    @ViewBuilder let content: () -> Content

    var body: some View {
        Group {
            if opensAtEnd {
                page.defaultScrollAnchor(.bottom, for: .initialOffset)
            } else {
                page
            }
        }
        .background(Tone.ground)
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
    }

    private var page: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) { content() }
                .padding(.horizontal, Space.gutter)
                .padding(.vertical, Space.groupedGutter)
                .readableColumn()
        }
        // The hard scroll-edge effect at the top (item 3570), as the system bars draw it: a page scrolled under
        // its title stops at a clear band instead of mixing with the title, in light and dark alike.
        .scrollEdgeEffectStyle(.hard, for: .top)
    }
}

/// A page that reads one thing first: the spinner while it comes, the failure with its way out, the content once there.
struct LoadedPage<Value: Sendable, Content: View>: View {
    let state: Loadable<Value>
    let retry: () -> Void
    @ViewBuilder let content: (Value) -> Content

    var body: some View {
        switch state {
        case .loading:
            LoadingState(message: String(localized: "Reading your Mac…", comment: "Settings: a page waits for its first read")).fillsScrollPage()
        case .failed(let failure):
            FailureBanner(failure: failure, retry: retry)
        case .loaded(let value):
            content(value)
        }
    }
}

/// The "Web" mark of a row that opens a page of the Mac's web app (Watch the Mac): a quiet word in a nested capsule.
struct WebMark: View {
    var body: some View {
        Text(String(localized: "Web", comment: "Settings: the mark of a row that opens the web page in the app"))
            .textRole(.label).fontWeight(.medium).foregroundStyle(Tone.secondary)
            .padding(.horizontal, Space.xs).padding(.vertical, 2)
            .background(Tone.nested, in: Capsule())
            .accessibilityLabel(String(localized: "Opens the web page", comment: "VoiceOver: the Web mark of a settings row"))
    }
}

/// A row that opens a page of Settings.
struct PageRow: View {
    let page: SettingsPage
    let systemImage: String
    let title: String
    let description: String?
    let detail: String?

    var body: some View {
        NavigationLink(value: page) {
            ListRow(systemImage: systemImage, title: title, description: description, accessory: detail.map { RowAccessory.detailAndChevron($0) } ?? .chevron)
        }
        .buttonStyle(RowPressStyle())
    }
}

/// Tokens as the owner reads them: "512M", "4,000M", "2.3M", "45k" (the web's `tokens_words`).
func tokenWords(_ tokens: Int, locale: Locale) -> String {
    let million: Double = 1_000_000
    if tokens >= 100_000_000 { return "\((Double(tokens) / million).formatted(.number.precision(.fractionLength(0)).locale(locale)))M" }
    if tokens >= 1_000_000 { return "\((Double(tokens) / million).formatted(.number.precision(.fractionLength(0...1)).locale(locale)))M" }
    if tokens >= 1000 { return "\(tokens / 1000)k" }
    return "\(tokens)"
}

/// What the app keeps of a read, for the order of its answers.
enum KeptRead: Hashable {
    case agents, teams, palette, mentionChats, assistant
}

/// Which of several reads of one thing, begun at different times, is the newest to have answered (item 3742).
struct ReadOrder: Equatable {
    private var begun: Int = 0
    private var answered: [KeptRead: Int] = [:]

    mutating func begin() -> Int {
        begun += 1
        return begun
    }

    /// Whether no read begun after `turn` has brought its answer.
    func isNewest(_ turn: Int, of kept: KeptRead) -> Bool { turn > answered[kept] ?? 0 }

    /// Takes the answer of the read begun as `turn`: one begun before it is late from now on.
    mutating func take(_ turn: Int, of kept: KeptRead) { answered[kept] = turn }
}
