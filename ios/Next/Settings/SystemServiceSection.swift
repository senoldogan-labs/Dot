import DotEngine
import SwiftUI

/// A snapshot, not another restart control. Unknown launchd readings never produce installation advice.
struct SystemServiceSection: View {
    let status: ServiceStatusView

    var body: some View {
        GroupedSection(header: String(localized: "Mac service", comment: "System: the Mac background service section"), footer: advice) {
            switch status.ownership {
            case .unknown:
                row(String(localized: "Dot could not read the Mac service.", comment: "System: the Mac could not read launchd"), "unknown", detail: status.reason)
            case .managed:
                row(String(localized: "The Mac service is running this Dot.", comment: "System: launchd owns the responding process"), "managed")
            case .notInstalled:
                row(String(localized: "The Mac service is not installed.", comment: "System: no service installed on the Mac"), "notInstalled")
            case .unmanaged:
                row(String(localized: "This Dot is running outside the Mac service.", comment: "System: service installed but does not own this process"), "unmanaged")
            }
            if status.ownership != .unknown {
                let job = jobState(status.state, loaded: status.jobLoaded)
                let exit = status.lastExit.map { value in String(localized: "Last exit: \(value)", comment: "System: launchd's last exit for the service") }
                row(String(localized: "Service job: \(job)", comment: "System: the service job's state"), "job", detail: exit)
                let watchdog = jobState(status.watchdogState, loaded: status.watchdogLoaded)
                row(String(localized: "Watchdog: \(watchdog)", comment: "System: state of the job that watches Dot"), "watchdog")
                switch status.restartWaiting {
                case .some(true):
                    row(String(localized: "A restart is waiting for Dot to be idle.", comment: "System: the Mac says a deferred restart is waiting"), "restartWaiting")
                case .some(false):
                    row(String(localized: "No restart is waiting.", comment: "System: the Mac has no pending restart"), "noRestart")
                default:
                    row(String(localized: "Restart status is unknown.", comment: "System: the Mac could not say whether a restart waits"), "restartUnknown")
                }
            }
        }
    }

    private var advice: String? {
        guard status.ownership == .notInstalled || status.ownership == .unmanaged else { return nil }
        return String(localized: "Set up the service on your Mac with dotx service install.", comment: "System: installation and repair are Mac-only; keep the command unchanged")
    }

    private func jobState(_ state: String?, loaded: Bool?) -> String {
        if loaded == false { return String(localized: "Not loaded", comment: "System: launchd has not loaded this job") }
        guard loaded == true, let state else { return String(localized: "Unknown", comment: "System: launchd could not report a job state") }
        switch state {
        case "running": return String(localized: "Running", comment: "This Mac: Tailscale runs")
        case "not running": return String(localized: "Not running", comment: "System: launchd has loaded the job but it is not running")
        default: return state
        }
    }

    private func row(_ title: String, _ id: String, detail: String? = nil) -> some View {
        ListRow(systemImage: nil, title: title, description: detail, accessory: .none)
            .accessibilityIdentifier("system.service.\(id)")
    }
}
