import DotEngine
import SwiftUI

/// Settings › Web search (item 2210): the engines web_search asks,
/// in turn, and the ones that are off; an engine is moved, turned on or off and tried from its menu, and a search API's
/// key is saved or removed. A key goes one way, as AI services' keys do: the phone sends it, and reads back only its
/// last characters. What an engine lacks and what it is are the daemon's words. Read once when the page opens and on
/// pull to refresh.
struct WebSearchPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<WebSearchView> = .loading
    @State private var problem: SettingsFailure?
    @State private var told: String?
    @State private var busy: Bool = false
    /// Which read is the newest asked for, so an older answer never lands over a newer one, nor over a change
    /// that has just been saved: a change that lands lets go of every read asked for before it.
    @State private var reads = PageReads()
    @State private var keying: SearchEngineView?
    @State private var keyText: String = ""
    @State private var removing: SearchEngineView?

    var body: some View {
        SettingsScroll(title: String(localized: "Web search", comment: "Settings row: the engines Dot searches the web with")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            if let told { Notice(tone: .info, message: told, dismiss: { self.told = nil }) }
            LoadedPage(state: state, retry: { Task { await load() } }) { view in
                let order: [String] = view.engines.filter(\.on).map(\.engine)
                GroupedSection(
                    header: String(localized: "Asked in this order", comment: "Web search section: the engines that are on, in turn"),
                    footer: view.saved
                        ? String(localized: "Dot asks the next engine when one fails or finds nothing.", comment: "Web search: how the order is used")
                        : String(localized: "Dot's automatic order. Moving or turning an engine on or off keeps your own.", comment: "Web search: the order is Dot's automatic one")
                ) {
                    ForEach(view.engines.filter(\.on)) { engine in engineMenu(engine, order: order) }
                }
                let off: [SearchEngineView] = view.engines.filter { !$0.on }
                if !off.isEmpty {
                    GroupedSection(header: String(localized: "Off", comment: "Web search section: the engines not asked"), footer: nil) {
                        ForEach(off) { engine in engineMenu(engine, order: order) }
                    }
                }
                if let free = view.exaFree {
                    GroupedSection(header: nil, footer: nil) {
                        ToggleRow(
                            systemImage: "magnifyingglass", title: freeSearchName, description: freeSearchLine,
                            isOn: Binding(
                                get: { free },
                                set: { on in Task { await write(told: nil) { api throws(DaemonRequestError) in try await api.setExaFree(on) } } }),
                            footnote: nil)
                    }
                    .accessibilityIdentifier("webSearch.exaFree")
                }
                let keyed: [SearchEngineView] = view.engines.filter { $0.keyName != nil }
                if !keyed.isEmpty {
                    GroupedSection(
                        header: String(localized: "Keys", comment: "Web search section: the search APIs' keys"),
                        footer: String(localized: "A key goes to your Mac and is never shown again.", comment: "Web search: keys are write only")
                    ) {
                        ForEach(keyed) { engine in keyRow(engine) }
                    }
                }
            }
        }
        .disabled(busy)
        .task { await load() }
        .pullsToRefresh { await load() }
        .alert(
            keying.map { String(localized: "Key for \($0.label)", comment: "Web search: the title of the key form; the argument is the engine") } ?? "",
            isPresented: Binding(get: { keying != nil }, set: { if !$0 { keying = nil } })
        ) {
            SecureField(String(localized: "Key", comment: "Web search: the key field"), text: $keyText)
            Button(String(localized: "Cancel", comment: "Browser: close the profile form"), role: .cancel) { keyText = "" }
            Button(String(localized: "Save", comment: "Web search: saves the key")) {
                let engine: String = keying?.engine ?? ""
                let value: String = keyText.trimmingCharacters(in: .whitespacesAndNewlines)
                keyText = ""
                Task { await write(told: nil) { api throws(DaemonRequestError) in try await api.saveSearchKey(engine, value: value) } }
            }
            .disabled(keyText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .confirmationDialog(
            String(localized: "Remove this key?", comment: "Web search: confirmation of removing a key"),
            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }), titleVisibility: .visible, presenting: removing
        ) { engine in
            Button(String(localized: "Remove", comment: "Web search: removes the key"), role: .destructive) {
                Task { await write(told: nil) { api throws(DaemonRequestError) in try await api.removeSearchKey(engine.engine) } }
            }
            Button(String(localized: "Cancel", comment: "Browser: close the profile form"), role: .cancel) {}
        }
    }

    /// An engine's row and its menu: move up or down and turn off while on, turn on while off, and try.
    private func engineMenu(_ engine: SearchEngineView, order: [String]) -> some View {
        Menu {
            if engine.on {
                Button {
                    saveOrder(movedOrder(order, engine: engine.engine, offset: -1))
                } label: { AppMenuLabel(String(localized: "Move up", comment: "Web search: asks this engine earlier"), systemImage: "arrow.up") }
                .disabled(order.first == engine.engine)
                Button {
                    saveOrder(movedOrder(order, engine: engine.engine, offset: 1))
                } label: { AppMenuLabel(String(localized: "Move down", comment: "Web search: asks this engine later"), systemImage: "arrow.down") }
                .disabled(order.last == engine.engine)
                Button {
                    saveOrder(order.filter { $0 != engine.engine })
                } label: { AppMenuLabel(String(localized: "Turn off", comment: "Web search: stops asking this engine"), systemImage: "minus.circle") }
                .disabled(order.count == 1)
            } else {
                Button { saveOrder(order + [engine.engine]) } label: { AppMenuLabel(String(localized: "Turn on", comment: "Web search: asks this engine, last"), systemImage: "plus.circle") }
            }
            if engine.engine != "browser" {
                Button {
                    Task { await tryEngine(engine) }
                } label: { AppMenuLabel(String(localized: "Try a search", comment: "Web search: one search with this engine"), systemImage: "magnifyingglass") }
            }
        } label: {
            ListRow(
                systemImage: engine.ready ? "checkmark.circle" : "exclamationmark.circle", title: engine.label,
                description: engine.needs.map { String(localized: "Needs \(macWords($0))", comment: "Web search: what an engine lacks; the argument is the daemon's words") } ?? macWords(engine.about),
                accessory: .chevron)
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("webSearch.engine")
    }

    @ViewBuilder private func keyRow(_ engine: SearchEngineView) -> some View {
        let set: Bool = engine.keySource != nil
        Button {
            keying = engine
        } label: {
            ListRow(
                systemImage: "key", title: engine.label, description: engine.keyName,
                accessory: .detailAndChevron(set ? "••\(engine.keyTail)" : String(localized: "Not set", comment: "Web search: no key is set for an engine")))
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("webSearch.key")
        // Only a key Dot's own file holds can be removed here; one from the environment or the Keychain is the Mac's.
        if engine.keySaved {
            Button(role: .destructive) {
                removing = engine
            } label: {
                ListRow(systemImage: nil, title: String(localized: "Remove the key of \(engine.label)", comment: "Web search: a row that removes a saved key; the argument is the engine"), description: nil, accessory: .none)
                    .foregroundStyle(Tone.failure)
            }
            .buttonStyle(RowPressStyle())
        }
    }

    private func load() async {
        guard let fresh = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.webSearch() }
        }) else { return }
        state = fresh
    }

    private func saveOrder(_ order: [String]) {
        Task { await write(told: nil) { api throws(DaemonRequestError) in try await api.setSearchOrder(order) } }
    }

    private func tryEngine(_ engine: SearchEngineView) async {
        guard !busy else { return }
        busy = true
        switch await model.write({ api throws(DaemonRequestError) in try await api.tryEngine(engine.engine) }) {
        case .success(let tried):
            problem = nil
            let seconds: String = tried.seconds.formatted(.number.precision(.fractionLength(1)))
            let titles: String = tried.titles.prefix(3).joined(separator: " · ")
            let reason: String = tried.error ?? ""
            told =
                tried.ok
                ? String(
                    localized: "\(engine.label) answered in \(seconds) s: \(titles)",
                    comment: "Web search: a try that worked; the arguments are the engine, the seconds and the first titles")
                : String(localized: "\(engine.label) failed: \(reason)", comment: "Web search: a try that failed; the arguments are the engine and the daemon's words")
        case .failure(let box): problem = box.failure
        }
        busy = false
    }

    private func write(told words: String?, _ call: (DaemonAPI) async throws(DaemonRequestError) -> WebSearchView) async {
        guard !busy else { return }
        busy = true
        switch await model.write(call) {
        case .success(let view):
            state = .loaded(view)
            _ = reads.begin()
            problem = nil
            told = words
        case .failure(let box): problem = box.failure
        }
        busy = false
    }
}
