import DotEngine
import SwiftUI

struct ProblemsPage: View {
    @Environment(AppModel.self) private var model
    @State private var state: Loadable<RepairView> = .loading
    @State private var looking = false
    @State private var lookFailure: String?
    nonisolated static var title: String { String(localized: "Problems", comment: "Settings: Dot’s book of detected problems") }

    var body: some View {
        SettingsScroll(title: Self.title) {
            LoadedPage(state: state, macPlace: macPlace, retry: { Task { await read() } }) { book in
                GroupedSection(header: nil, footer: nil) {
                    Button { Task { await look() } } label: {
                        ListRow(systemImage: "magnifyingglass", title: String(localized: "Look now", comment: "Problems: checks Dot’s record now"),
                                description: book.lookedAt.map(time), accessory: .none)
                    }
                    .buttonStyle(RowPressStyle())
                    .disabled(looking)
                    .accessibilityIdentifier("settings.problems.look")
                    if looking { ProgressView().frame(maxWidth: .infinity) }
                }
                if let lookFailure {
                    Notice(tone: .failure, message: lookFailure, dismiss: nil)
                        .accessibilityIdentifier("settings.problems.look-failure")
                }
                if book.problems.isEmpty {
                    GroupedSection(header: nil, footer: nil) {
                        ListRow(systemImage: nil,
                                title: String(localized: "No problems recorded", comment: "Problems: Dot’s problem book is empty"),
                                description: nil, accessory: .none)
                    }
                } else {
                    rows(book.problems.filter(\.open), header: nil)
                    rows(book.problems.filter { !$0.open }, header: String(localized: "Settled problems", comment: "Problems: section of previously resolved or closed problems"))
                }
            }
        }
        .task { if case .loading = state { await read() } }
    }

    private var macPlace: String { String(localized: "Settings › Diagnostics", comment: "Where on the Mac: diagnostics") }

    @ViewBuilder private func rows(_ problems: [ProblemView], header: String?) -> some View {
        if !problems.isEmpty {
            GroupedSection(header: header, footer: nil) {
                ForEach(problems) { problem in
                    let count = problem.count.formatted(), first = time(problem.firstAt), last = time(problem.lastAt)
                    let summary = String(localized: "Occurrences: \(count) · First seen: \(first) · Last seen: \(last)", comment: "Problems: occurrence count, first and last time the problem was seen")
                    NavigationRow(systemImage: nil, title: problem.title,
                                  description: problem.note.isEmpty ? summary : summary + "\n" + problem.note, detail: nil) {
                        SettingsScroll(title: problem.title) {
                            GroupedSection(header: String(localized: "Evidence", comment: "Problems: recorded evidence for this problem"), footer: nil) {
                                Text(verbatim: problem.evidence.joined(separator: "\n\n"))
                                    .textRole(.body).foregroundStyle(Tone.text).padding(Space.groupedGutter)
                                    .accessibilityIdentifier("settings.problems.evidence")
                            }
                        }
                    }
                    .accessibilityIdentifier("settings.problems.problem.\(problem.id)")
                }
            }
        }
    }

    private func time(_ seconds: TimeInterval) -> String {
        Date(timeIntervalSince1970: seconds).formatted(date: .abbreviated, time: .shortened)
    }

    private func read() async {
        state = .loading
        state = await model.read { api throws(DaemonRequestError) in try await api.repair() }
    }

    private func look() async {
        guard !looking else { return }
        guard let api = model.settingsAPI else { lookFailure = failureWords(.unreachable, macPlace: macPlace); return }
        looking = true
        lookFailure = nil
        defer { looking = false }
        do throws(DaemonRequestError) {
            state = .loaded(try await api.lookAtProblems())
        } catch {
            lookFailure = lookFailureWords(error)
        }
    }

    private func lookFailureWords(_ error: DaemonRequestError) -> String {
        switch (error.statusCode, error.detail) {
        case (409, "this daemon schedules nothing, so it makes no look at its record"):
            String(localized: "Dot can’t check its record because its scheduler isn’t running.", comment: "Problems: a manual check was refused because the scheduler is off")
        case (409, "the emergency stop is engaged: release it, then look again"):
            String(localized: "Release the emergency stop before checking for problems.", comment: "Problems: a manual check was refused because the emergency stop is on")
        case (500, "the look at Dot's record failed: the daemon's log says why"):
            String(localized: "Dot couldn’t check its record. See Diagnostics for details.", comment: "Problems: a manual check failed; the Mac’s log has the details")
        default:
            failureWords(settingsFailure(error), macPlace: macPlace)
        }
    }
}
