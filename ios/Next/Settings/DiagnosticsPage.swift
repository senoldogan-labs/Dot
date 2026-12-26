import DotEngine
import DotLook
import SwiftUI
import UIKit

private func diagnosticNextStepWords(_ finding: DiagnosticFinding) -> String {
    switch finding {
    case .healthy: String(localized: "No issues found — nothing to do right now.", comment: "Diagnostics: next step when the last 24 hours are healthy")
    case .unexpectedRestarts: String(localized: "Restart warnings — open Logs below to inspect dotx.log, or check Health and version.", comment: "Diagnostics: worst finding and next step after unexpected restarts")
    case .stalledTasks, .failedTasks: String(localized: "Open the affected chat on Home to check why work stopped.", comment: "Diagnostics: next step for stalled or failed work")
    case .scheduleTrouble: String(localized: "Failed runs or skipped routines — open Settings › Scheduled tasks to check history.", comment: "Diagnostics: worst finding and next step after schedule failures or skips")
    case .errorsOrHighUse: String(localized: "Errors, unusually high usage or worsening health — open Logs below or Settings › Usage.", comment: "Diagnostics: worst finding and next step after elevated errors or model usage")
    }
}

struct DiagnosticsPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var summaryState: Loadable<DiagnosticHealth> = .loading
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Diagnostics", comment: "Maintenance: diagnose Dot on the Mac")) {
            summaryCard
            GroupedSection(header: nil, footer: nil) {
                NavigationRow(systemImage: "cpu", title: String(localized: "Processes", comment: "Diagnostics: processes on the Mac"),
                              description: nil, detail: nil) { DiagnosticProcessesPage() }
                NavigationRow(systemImage: "internaldrive", title: String(localized: "Disk", comment: "Diagnostics: Dot's use of disk space"),
                              description: nil, detail: nil) { DiagnosticDiskPage() }
                NavigationRow(systemImage: "pause.circle", title: String(localized: "Pauses", comment: "Diagnostics: times Dot stopped responding"),
                              description: nil, detail: nil) { DiagnosticPausesPage() }
                NavigationRow(systemImage: "doc.text", title: String(localized: "Logs", comment: "Diagnostics: Dot's log files"),
                              description: nil, detail: nil) { DiagnosticLogsPage() }
            }
        }
        .task { await loadSummary() }
        .pullsToRefresh { await loadSummary() }
    }

    @ViewBuilder private var summaryCard: some View {
        switch summaryState {
        case .loading: ProgressView().tint(Tone.secondary).frame(maxWidth: .infinity).padding(Space.groupedGutter)
        case .failed(let failure): FailureBanner(failure: failure, retry: { Task { await loadSummary() } })
        case .loaded(let health):
            let worst = diagnosticWorstFinding(health)
            let when = Date(timeIntervalSince1970: health.readAt).formatted(date: .abbreviated, time: .shortened)
            let counts = String(
                localized: "\(health.started) tasks (\(health.done) done, \(health.failed) failed) · \(health.toolErrors)/\(health.toolCalls) failed tool calls · \(health.logErrors) log errors",
                comment: "Diagnostics: rolling 24-hour task, tool and log counts")
            let header = String(localized: "Last 24 hours · read at \(when)", comment: "Diagnostics: rolling window and time the summary was read")
            GroupedSection(header: header, footer: nil) {
                ListRow(systemImage: worst == .healthy ? "checkmark.circle" : "exclamationmark.circle",
                        title: counts, description: nil, accessory: .none)
                    .accessibilityIdentifier("diagnostics.summary")
                ListRow(systemImage: "arrow.forward.circle", title: diagnosticNextStepWords(worst),
                        description: nil, accessory: .none)
                    .accessibilityIdentifier("diagnostics.nextStep")
            }
        }
    }

    private func loadSummary() async {
        let mine: Int = reads.begin()
        let latest: Loadable<DiagnosticHealth> = await model.read { api throws(DaemonRequestError) in try await api.diagnosticHealth() }
        if reads.accepts(mine) { summaryState = latest }
    }
}

private struct DiagnosticProcessesPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.scenePhase) private var phase: ScenePhase
    @State private var state: Loadable<DiagnosticProcesses> = .loading
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Processes", comment: "Diagnostics: processes on the Mac")) {
            LoadedPage(state: state, retry: { Task { await load() } }) { picture in
                GroupedSection(header: nil, footer: nil) {
                    ForEach(picture.processes) { process in
                        let cpu = (process.cpuPercent / 100).formatted(.percent.precision(.fractionLength(1)))
                        let running = Duration.seconds(process.runningSeconds).formatted(.units(allowed: [.days, .hours, .minutes, .seconds], width: .abbreviated))
                        ListRow(systemImage: nil, title: process.name,
                                description: String(localized: "ID \(process.pid) · \(cpu) processor · \(running)", comment: "Diagnostics: process identifier, CPU use and time running"),
                                accessory: .detail(fileSize(process.memoryBytes)))
                    }
                }
            }
        }
        .pullsToRefresh { await load() }
        .task(id: phase) {
            guard phase == .active else { return }
            while !Task.isCancelled {
                await load()
                do { try await Task.sleep(for: .seconds(5)) } catch { return }
            }
        }
    }

    private func load() async {
        let mine: Int = reads.begin()
        let latest = await model.read { api throws(DaemonRequestError) in try await api.diagnosticProcesses() }
        if reads.accepts(mine) { state = latest }
    }
}

private struct DiagnosticDiskPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<DiagnosticDisk> = .loading
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Disk", comment: "Diagnostics: Dot's use of disk space")) {
            LoadedPage(state: state, retry: { Task { await load() } }) { disk in
                GroupedSection(header: nil, footer: nil) {
                    ForEach(disk.folders) { folder in
                        ListRow(systemImage: nil, title: folder.name, description: folder.paths.joined(separator: "\n"),
                                accessory: .detail(fileSize(folder.bytes)))
                    }
                }
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func load() async {
        let mine: Int = reads.begin()
        let latest: Loadable<DiagnosticDisk> = await model.read { api throws(DaemonRequestError) in try await api.diagnosticDisk() }
        if reads.accepts(mine) { state = latest }
    }
}

private struct DiagnosticPausesPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<DiagnosticPauses> = .loading
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Pauses", comment: "Diagnostics: times Dot stopped responding")) {
            LoadedPage(state: state, retry: { Task { await load() } }) { pauses in
                GroupedSection(header: nil, footer: nil) {
                    if pauses.stalls.isEmpty {
                        ListRow(systemImage: "checkmark.circle",
                                title: String(localized: "Dot has not stopped answering for more than \(pauses.threshold.formatted()) seconds since it started.",
                                              comment: "Diagnostics: no pause longer than the given number of seconds"),
                                description: nil, accessory: .none)
                    }
                    ForEach(Array(pauses.stalls.enumerated()), id: \.offset) { _, pause in
                        DisclosureGroup {
                            Text(verbatim: pause.stack).dotRole(.code).textSelection(.enabled).padding(Space.groupedGutter)
                        } label: {
                            ListRow(systemImage: nil, title: Date(timeIntervalSince1970: pause.beganAt).formatted(),
                                    description: pause.ongoing ? String(localized: "Still paused", comment: "Diagnostics: a pause is ongoing") : nil,
                                    accessory: .detail(Duration.seconds(pause.seconds).formatted()))
                        }
                        .disclosureGroupStyle(DetailFoldStyle())
                    }
                }
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func load() async {
        let mine: Int = reads.begin()
        let latest: Loadable<DiagnosticPauses> = await model.read { api throws(DaemonRequestError) in try await api.diagnosticPauses() }
        if reads.accepts(mine) { state = latest }
    }
}

private struct DiagnosticLogsPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<DiagnosticLogs> = .loading
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Logs", comment: "Diagnostics: Dot's log files")) {
            LoadedPage(state: state, retry: { Task { await load() } }) { logs in
                GroupedSection(header: nil, footer: nil) {
                    if logs.files.isEmpty {
                        ListRow(systemImage: nil, title: String(localized: "No logs yet", comment: "Diagnostics: the Mac has no logs"),
                                description: nil, accessory: .none)
                    }
                    ForEach(logs.files) { file in
                        NavigationRow(systemImage: nil, title: file.name, description: nil, detail: fileSize(file.bytes)) {
                            DiagnosticLogPage(name: file.name)
                        }
                    }
                }
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func load() async {
        let mine: Int = reads.begin()
        let latest: Loadable<DiagnosticLogs> = await model.read { api throws(DaemonRequestError) in try await api.diagnosticLogs() }
        if reads.accepts(mine) { state = latest }
    }
}

private struct DiagnosticLogPage: View {
    let name: String
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<DiagnosticLogTail> = .loading
    @State private var reads = PageReads()
    @State private var filter: String = ""

    var body: some View {
        SettingsScroll(title: name) {
            LoadedPage(state: state, retry: { Task { await load() } }) { tail in
                let needle = filter.trimmingCharacters(in: .whitespacesAndNewlines)
                let lines = needle.isEmpty ? tail.lines : tail.lines.filter { $0.localizedCaseInsensitiveContains(needle) }
                GroupedSection(header: nil, footer: nil) {
                    TextField(String(localized: "Filter the lines", comment: "Diagnostics: search the loaded log lines"), text: $filter)
                        .textRole(.body).padding(Space.groupedGutter)
                    if lines.isEmpty {
                        Text(needle.isEmpty
                             ? String(localized: "The log is empty.", comment: "Diagnostics: the log has no lines")
                             : String(localized: "No line holds these words.", comment: "Diagnostics: the search found nothing"))
                            .textRole(.body).padding(Space.groupedGutter)
                    } else {
                        Text(verbatim: lines.joined(separator: "\n")).dotRole(.code).textSelection(.enabled)
                            .padding(Space.groupedGutter).frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                Button(String(localized: "Copy", comment: "Diagnostics: copies the shown log lines")) {
                    UIPasteboard.general.string = lines.joined(separator: "\n")
                }
                .buttonStyle(SecondaryButtonStyle())
                .disabled(lines.isEmpty)
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func load() async {
        let mine: Int = reads.begin()
        let latest: Loadable<DiagnosticLogTail> = await model.read { api throws(DaemonRequestError) in try await api.diagnosticLog(name, lines: 300) }
        if reads.accepts(mine) { state = latest }
    }
}
