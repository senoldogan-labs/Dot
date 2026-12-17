import DotEngine
import SwiftUI

struct BackupsPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var state: Loadable<BackupsView> = .loading

    nonisolated static var title: String { String(localized: "Backups", comment: "Settings page listing the Mac's database copies") }

    var body: some View {
        SettingsScroll(title: Self.title) {
            LoadedPage(state: state, macPlace: "dotx backup list", retry: { Task { await load() } }) { view in
                GroupedSection(header: nil, footer: nil) {
                    switch view.state {
                    case .ok:
                        ListRow(systemImage: nil, title: String(localized: "Last successful backup", comment: "Backups: date of the most recent confirmed copy"),
                                description: view.lastMadeAt.map(date) ?? String(localized: "No confirmed time", comment: "Backups: copies exist but none is dated in the past"),
                                accessory: .none)
                            .accessibilityIdentifier("backups.last")
                    case .noneYet:
                        ListRow(systemImage: nil, title: String(localized: "No backups yet", comment: "Backups: the Mac found no copies"),
                                description: nil, accessory: .none)
                            .accessibilityIdentifier("backups.empty")
                    case .unreadable:
                        ListRow(systemImage: nil, title: String(localized: "The backup folder could not be read.", comment: "Backups: the Mac cannot list copies"),
                                description: view.problem, accessory: .none)
                            .accessibilityIdentifier("backups.unreadable")
                    }
                    if let kept = view.kept {
                        ListRow(systemImage: nil, title: String(localized: "Copies kept", comment: "Backups: total count, including copies not listed"),
                                description: nil, accessory: .detail(kept.formatted(.number.locale(locale))))
                            .accessibilityIdentifier("backups.kept")
                    }
                }
                if !view.copies.isEmpty {
                    GroupedSection(header: String(localized: "Newest copies", comment: "Backups: recent copies returned by the Mac"), footer: nil) {
                        ForEach(view.copies, id: \.name) { copy in
                            ListRow(systemImage: nil, title: copy.name, description: date(copy.madeAt),
                                    accessory: .detail(copy.size.formatted(.byteCount(style: .file).locale(locale))))
                                .accessibilityIdentifier("backups.copy.\(copy.name)")
                        }
                    }
                }
                GroupedSection(header: nil, footer: nil) {
                    ListRow(systemImage: nil, title: String(localized: "Restore on your Mac", comment: "Backups: directions only; restoration is done on the Mac"),
                            description: view.recovery, accessory: .none)
                        .accessibilityIdentifier("backups.recovery")
                }
            }
        }
        .task { await load() }
        .refreshable { await load() }
    }

    private func date(_ seconds: TimeInterval) -> String {
        Date(timeIntervalSince1970: seconds).formatted(.dateTime.year().month().day().hour().minute().locale(locale))
    }

    private func load() async {
        state = await model.read { api throws(DaemonRequestError) in try await api.backups() }
    }
}
