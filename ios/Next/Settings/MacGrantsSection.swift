import DotEngine
import SwiftUI

/// The restart row and its Health checks destination share the same GET and the time it answered.
@MainActor @Observable final class MacPermissionsReading {
    private(set) var state: Loadable<MacPermissions> = .loading
    private(set) var readAt: Date?
    private(set) var reading = false
    /// Which ask is the newest, so only its answer lands.
    private var reads = PageReads()

    func refresh(_ model: AppModel) async {
        // A newer ask starts its own read instead of being turned away while one is on its way, as a pull during
        // the row's first read was: the answer it asked for is the one that must land.
        let mine: Int = reads.begin()
        reading = true
        // Opening Health checks may cancel the row's view task. Finish the same bounded read for its destination,
        // which is why the answer is taken on `isNewest` alone and not refused for a cancelled asker.
        let result = await Task {
            await model.read { api throws(DaemonRequestError) in try await api.restartAvailability() }
        }.value
        // An older answer finishing first neither lands nor clears `reading`: the newest ask is still on its way.
        guard reads.isNewest(mine) else { return }
        readAt = result.value == nil ? nil : Date()
        state = result
        reading = false
    }
}

struct MacGrantsSection: View {
    let reading: MacPermissionsReading
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale

    var body: some View {
        GroupedSection(header: String(localized: "Mac permissions", comment: "Health checks: desktop permissions reported by the paired Mac"), footer: missingHint) {
            switch reading.state {
            case .loading:
                ProgressView()
            case .failed(let failure):
                FailureBanner(failure: failure, retry: nil)
            case .loaded(let report):
                grant("accessibility", String(localized: "Accessibility", comment: "Mac grant: accessibility access"), report.accessibility)
                grant("input_events", String(localized: "Posting input events", comment: "Mac grant: sending keyboard and pointer input"), report.inputEvents)
                grant("screen_recording", String(localized: "Screen Recording", comment: "Mac grant: reading screen contents"), report.screenRecording)
                ListRow(systemImage: "macwindow", title: String(localized: "Mac program", comment: "Health checks: the program macOS holds responsible for Dot"), description: nil,
                        accessory: .detail(report.programName ?? unknown))
                if let at = reading.readAt {
                    ListRow(systemImage: "clock", title: String(localized: "Read on this iPhone", comment: "Mac permissions: time the phone received the Mac's answer"), description: nil,
                            accessory: .detail(at.formatted(.dateTime.year().month().day().hour().minute().second().locale(locale))))
                }
            }
            Button { Task { await reading.refresh(model) } } label: {
                ListRow(systemImage: "arrow.clockwise", title: String(localized: "Recheck", comment: "Mac permissions: read the grants again without asking for access"), description: nil, accessory: .none)
            }
            .buttonStyle(RowPressStyle())
            .disabled(reading.reading)
            .accessibilityIdentifier("system.grants.recheck")
        }
    }

    private var unknown: String {
        String(localized: "Not reported", comment: "Mac permissions: this Mac did not report this field")
    }

    private var missingHint: String? {
        guard let report = reading.state.value, [report.accessibility, report.inputEvents, report.screenRecording].contains(false) else { return nil }
        return String(localized: "Turn on missing permissions in System Settings on your Mac.", comment: "Mac permissions: changing grants stays on the Mac")
    }

    private func grant(_ key: String, _ title: String, _ granted: Bool?) -> some View {
        let state = switch granted {
        case .some(true): String(localized: "Granted", comment: "Mac permission: the program has access")
        case .some(false): String(localized: "Missing", comment: "Mac permission: the program does not have access")
        case nil: unknown
        }
        return ListRow(systemImage: nil, title: title, description: nil, accessory: .detail(state))
            .accessibilityIdentifier("system.grant.\(key)")
    }
}
