import DotEngine
import SwiftUI

/// Settings › Maintenance › Snapshots (item 2213), the phone's side of the web's Settings › Snapshots: a double tap of
/// ⌘ on the Mac (or its shortcut) captures the window in front for the next message. Each switch holds on the Mac at
/// once. Read once when the page opens and on pull to refresh.
struct SnapshotsPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<SnapshotsView> = .loading
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false

    private let macPlace: String = String(localized: "Settings › Snapshots", comment: "Where on the Mac: the Snapshots page")

    var body: some View {
        SettingsScroll(title: String(localized: "Snapshots", comment: "Settings: capturing a Mac window for a message (item 2213)")) {
            if let problem { FailureBanner(failure: problem, macPlace: macPlace, retry: nil) }
            LoadedPage(state: state, macPlace: macPlace, retry: { Task { await load() } }) { view in
                GroupedSection(
                    header: nil,
                    footer: view.enabled && !view.listening
                        ? (view.problem ?? String(localized: "Your Mac is starting to watch the ⌘ key.", comment: "Snapshots: on but not listening yet"))
                        : String(localized: "Captures the window in front on your Mac with \(view.shortcut) and attaches it to your next message.", comment: "Snapshots: what it does; the argument is the shortcut")
                ) {
                    switchRow(.enabled, String(localized: "Snapshots", comment: "Settings: capturing a Mac window for a message (item 2213)"), on: view.enabled)
                }
                if view.enabled {
                    GroupedSection(header: String(localized: "Capture", comment: "Snapshots section: how a capture is taken"), footer: nil) {
                        switchRow(.doubleTap, String(localized: "Double tap of ⌘ too", comment: "Snapshots: a double tap of Command also captures"), on: view.doubleTap)
                        switchRow(.appText, String(localized: "Include the app's text", comment: "Snapshots: the window's text and buttons go with the picture"), on: view.appText)
                        switchRow(.openDot, String(localized: "Open Dot after a capture", comment: "Snapshots: Dot comes forward after a capture"), on: view.openDot)
                    }
                    GroupedSection(header: String(localized: "Feedback", comment: "Snapshots section: what a capture shows and plays"), footer: nil) {
                        switchRow(.flash, String(localized: "Flash the screen", comment: "Snapshots: the screen flashes on a capture"), on: view.flash)
                        switchRow(.animations, String(localized: "Animations", comment: "Snapshots: the capture's animations"), on: view.animations)
                        Picker(selection: Binding(get: { view.sound }, set: { sound in Task { await write { api throws(DaemonRequestError) in try await api.setSnapshotSound(sound) } } })) {
                            ForEach(SnapshotsView.sounds, id: \.self) { sound in Text(soundWords(sound)).tag(sound) }
                        } label: {
                            Text(String(localized: "Sound", comment: "Snapshots: the sound of a capture")).textRole(.body).foregroundStyle(Tone.text)
                        }
                        .pickerStyle(.menu)
                        .padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
                        .accessibilityIdentifier("snapshots.sound")
                    }
                }
            }
        }
        .disabled(busy)
        .task { await load() }
        .refreshable { if !busy { await load() } }
    }

    private func switchRow(_ key: SnapshotSwitch, _ title: String, on: Bool) -> some View {
        ToggleRow(
            systemImage: nil, title: title, description: nil,
            isOn: Binding(get: { on }, set: { value in Task { await write { api throws(DaemonRequestError) in try await api.setSnapshotSwitch(key, on: value) } } }), footnote: nil
        )
        .accessibilityIdentifier("snapshots.\(key.rawValue)")
    }

    private func soundWords(_ sound: String) -> String {
        switch sound {
        case "click": String(localized: "Click", comment: "Snapshots: a sound")
        case "pop": String(localized: "Pop", comment: "Snapshots: a sound")
        case "glass": String(localized: "Glass", comment: "Snapshots: a sound")
        default: String(localized: "Off", comment: "A switch's off state")
        }
    }

    private func load() async {
        state = await model.read { api throws(DaemonRequestError) in try await api.snapshots() }
    }

    private func write(_ call: (DaemonAPI) async throws(DaemonRequestError) -> SnapshotsView) async {
        busy = true
        switch await model.write(call) {
        case .success(let view):
            state = .loaded(view)
            problem = nil
        case .failure(let box): problem = box.failure
        }
        busy = false
    }
}
