import DotEngine
import SwiftUI

struct FullDoctorSection: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var report: FullDoctorReport?
    @State private var feedback: FullDoctorReadback?
    @State private var failure: SettingsFailure?
    @State private var unsupported = false
    @State private var reading = false
    @State private var posting = false
    @State private var confirming = false

    private var title: String { String(localized: "Run full check", comment: "Health checks: start the Mac's full check") }

    var body: some View {
        Group {
            if !unsupported {
                GroupedSection(header: nil, footer: nil) {
                    if report == nil && failure == nil { ProgressView() }
                    if let report {
                        Button { confirming = true } label: {
                            ListRow(systemImage: "stethoscope", title: title, description: nil, accessory: .none)
                        }
                        .buttonStyle(RowPressStyle())
                        .accessibilityIdentifier("system.fullCheck")
                        .disabled(posting || reading || failure != nil || report.state == .running)
                        if posting || (failure == nil && report.state == .running) {
                            ProgressView(String(localized: "Checking your Mac…", comment: "Health checks: the full check is running"))
                        }
                        if let feedback {
                            Notice(tone: .warn, message: feedback == .alreadyRunning
                                   ? String(localized: "A full check was already running.", comment: "Health checks: the Mac refused a second run")
                                   : String(localized: "The request was not confirmed. No second check was started.", comment: "Health checks: a readback does not confirm the requested run"),
                                   dismiss: nil)
                        }
                        if report.state == .timedOut, let problem = report.problem {
                            Notice(tone: .warn, message: problem, dismiss: nil)
                        }
                        if let time = report.ranAt {
                            let date = Date(timeIntervalSince1970: time).formatted()
                            Text(String(localized: "Last completed check: \(date)", comment: "Health checks: date and time of the last finished check"))
                                .textRole(.footnote).accessibilityIdentifier("system.fullCheck.result")
                            SystemCheckRows(checks: report.checks)
                        } else if !posting && failure == nil && report.state == .never {
                            Text(String(localized: "No full check since Dot started.", comment: "Health checks: there is no stored result")).textRole(.footnote)
                        }
                    }
                    if let failure {
                        FailureBanner(failure: failure, macPlace: systemPlace, retry: { Task { await refresh() } })
                    } else if report?.state == .running || feedback != nil {
                        Button(String(localized: "Check again", comment: "Health checks: read the latest result without starting a check")) {
                            Task { await refresh() }
                        }.disabled(reading || posting)
                    }
                }
            }
        }
        .task { await refresh() }
        .confirmationDialog(title, isPresented: $confirming, titleVisibility: .visible) {
            Button(title) { Task { await run() } }.accessibilityIdentifier("system.fullCheck.confirm")
            Button(String(localized: "Cancel", comment: "Cancels the confirmation"), role: .cancel) {}
        } message: {
            Text(String(localized: "This takes a while and opens a browser on your Mac.", comment: "Health checks: what the owner confirms before a full check"))
        }
    }

    private func refresh() async {
        guard !reading && !posting else { return }
        guard let api = model.settingsAPI else { failure = .unreachable; return }
        reading = true
        defer { reading = false }
        do throws(DaemonRequestError) { accept(.success(try await api.lastFullCheck())) }
        catch { accept(.failure(error)) }
    }

    private func run() async {
        guard !reading && !posting, failure == nil, let report, report.state != .running else { return }
        guard let api = model.settingsAPI else { failure = .unreachable; return }
        posting = true
        feedback = nil
        defer { posting = false }
        do throws(DaemonRequestError) {
            switch try await api.runFullCheck() {
            case .answered(let result): accept(.success(result))
            case .readBack(let why, let latest): feedback = why; accept(latest)
            }
        } catch { accept(.failure(error)) }
    }

    private func accept(_ result: Result<FullDoctorReport, DaemonRequestError>) {
        switch result {
        case .success(let value): report = value; failure = nil; unsupported = false
        case .failure(let error):
            unsupported = false
            if case .status("/api/doctor/full", 404, _) = error, error.detail == "Not Found" { unsupported = true }
            failure = settingsFailure(error)
        }
    }
}
