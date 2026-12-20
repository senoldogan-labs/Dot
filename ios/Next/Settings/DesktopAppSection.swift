import DotEngine
import SwiftUI

/// Maintenance's Dot.app section (item 2207), the phone's side of the web's Settings › System › Desktop app: whether
/// Dot.app opens when you log in to the Mac, and the language of its own words. The shell reads them from the config
/// file each second, so a change takes effect on the Mac within a second. A daemon before the route shows nothing.
struct DesktopAppSection: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var settings: DesktopAppView?
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false

    private var macPlace: String { String(localized: "Settings › System", comment: "Where on the Mac: the System page") }

    var body: some View {
        // A stack, not a `Group`: a group hands its `.task` to each view in it, and with nothing read yet it holds none, so
        // the read never ran and the section never showed (ios.yml run 48135454002, `testDotAppsOwnSettingsStandInMaintenance`).
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            if let problem { FailureBanner(failure: problem, macPlace: macPlace, retry: nil) }
            if let settings {
                GroupedSection(
                    header: String(localized: "Dot app on your Mac", comment: "Maintenance section: the desktop app's own settings"),
                    footer: String(localized: "Applies on your Mac within a second.", comment: "Maintenance: when a desktop app setting takes effect")
                ) {
                    ToggleRow(
                        systemImage: "power", title: String(localized: "Open at login", comment: "Maintenance: Dot.app opens when the owner logs in to the Mac"),
                        description: nil,
                        isOn: Binding(get: { settings.startAtLogin }, set: { on in write { api throws(DaemonRequestError) in try await api.setDesktopAppStartAtLogin(on) } }), footnote: nil
                    )
                    .accessibilityIdentifier("desktopApp.login")
                    Picker(
                        selection: Binding(get: { settings.language }, set: { language in write { api throws(DaemonRequestError) in try await api.setDesktopAppLanguage(language) } })
                    ) {
                        Text(verbatim: "English").tag("en")
                        Text(verbatim: "Türkçe").tag("tr")
                    } label: {
                        Text(String(localized: "Menu language", comment: "Maintenance: the language of Dot.app's own menus and words"))
                            .textRole(.body).foregroundStyle(Tone.text)
                    }
                    .pickerStyle(.menu)
                    .padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
                    .accessibilityIdentifier("desktopApp.language")
                }
                .disabled(busy)
            }
        }
        .task { await load() }
    }

    private func load() async {
        switch await model.read({ api throws(DaemonRequestError) in try await api.desktopApp() }) {
        case .loaded(let read): settings = read
        // A daemon before the route has no such setting: the section stays away rather than saying so twice (the page
        // above says what an unreachable Mac is).
        case .failed(.daemonTooOld), .failed(.unreachable), .loading: settings = nil
        case .failed(let failure): problem = failure
        }
    }

    private func write(_ call: @escaping @Sendable (DaemonAPI) async throws(DaemonRequestError) -> DesktopAppView) {
        Task {
            busy = true
            switch await model.write(call) {
            case .success(let saved):
                settings = saved
                problem = nil
            case .failure(let box): problem = box.failure
            }
            busy = false
        }
    }
}
