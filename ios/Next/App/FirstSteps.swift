import DotEngine
import SwiftUI

// The first steps of a Dot that started with an empty store (item 3595), on Home as on the web (item 811): titles
// only, a check on a done step, Hide puts the card away for good on this phone. One read of
// `GET /api/assistant/first-steps` when Home appears and one on the return from Settings, so a step done there
// shows its check; no polling.

/// One first step as Home lists it: the server's id, its title, and whether it is done.
struct FirstStepRow: Identifiable, Equatable, Sendable {
    let id: String
    let done: Bool

    var title: String {
        switch id {
        case "name": String(localized: "Tell Dot your name", comment: "Home first steps: the owner gives their name in Settings › Profile")
        case "passwords": String(localized: "Bring your passwords", comment: "Home first steps: import passwords into the vault")
        case "imessage": String(localized: "Reach Dot from iMessage", comment: "Home first steps: pair an iMessage handle in Settings › Channels")
        case "phone": String(localized: "Pair your phone", comment: "Home first steps: pair a phone in Settings › Devices")
        case "apps": String(localized: "Connect your apps", comment: "Home first steps: connect an app in Connect apps")
        default: String(localized: "Introduce yourself", comment: "Home first steps: write to Dot who you are")
        }
    }
}

/// The steps of `view` in their fixed order (pure, item 3595); a step this build does not name is left out.
func firstStepRows(_ view: FirstStepsView) -> [FirstStepRow] {
    let done: [String: Bool] = Dictionary(view.steps.map { ($0.id, $0.done) }, uniquingKeysWith: { first, _ in first })
    return ["name", "passwords", "imessage", "phone", "apps", "chat"].compactMap { id in
        done[id].map { FirstStepRow(id: id, done: $0) }
    }
}

/// Whether the card is shown for `view` (pure, item 3595): Dot is fresh, a step is left, and the owner has not
/// hidden it on this phone.
func showsFirstSteps(_ view: FirstStepsView, hidden: Bool) -> Bool {
    let rows: [FirstStepRow] = firstStepRows(view)
    return view.fresh && !hidden && rows.contains { !$0.done }
}

/// The card under Home's waiting rows (item 3595). `openSettings` opens the Settings root at a start (item 3615),
/// `openChat` opens Dot's chat; `settingsReturns` counts returns from Settings, each one a fresh read.
struct FirstStepsCard: View {
    let settingsReturns: Int
    let openSettings: (SettingsStart) -> Void
    let openChat: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @AppStorage(PrefKey.firstStepsHidden) private var hidden: Bool = false
    @State private var view: FirstStepsView?

    var body: some View {
        Group {
            // A fixture scene sets its steps in the scene's onAppear, which can come after this card's first read.
            if let view = model.fixtureFirstSteps ?? view, showsFirstSteps(view, hidden: hidden) {
                card(firstStepRows(view))
            }
        }
        .task(id: settingsReturns) { await read() }
    }

    private func read() async {
        guard !hidden else { return }
        guard model.fixtureFirstSteps == nil, model.fixtureMac == nil else { return }  // a fixture scene without the card reads nothing
        if case .loaded(let read) = await model.read({ api throws(DaemonRequestError) in try await api.firstSteps() }) {
            view = read
        }
    }

    private func card(_ rows: [FirstStepRow]) -> some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            head(rows).padding(.horizontal, Space.m)
            ForEach(rows) { row in stepRow(row) }
        }
        .padding(.vertical, Space.xs).frame(maxWidth: .infinity, alignment: .leading)
        .background(Tone.card, in: rounded(Radius.section))
        .padding(.horizontal, Space.gutter).padding(.bottom, Space.s)
        .accessibilityElement(children: .contain).accessibilityIdentifier("home.firstSteps")
    }

    /// The heading, the count and Hide. At the accessibility sizes they stand on two lines, so none of the words wrap
    /// through each other.
    private func head(_ rows: [FirstStepRow]) -> some View {
        let heading = HStack(spacing: Space.xs) {
            Symbol(name: "checklist", context: .tool).foregroundStyle(Tone.secondary).accessibilityHidden(true)
            Text(String(localized: "First steps", comment: "Home: the first steps card's heading"))
                .textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.secondary).accessibilityAddTraits(.isHeader)
        }
        let large: Bool = dynamicTypeSize.isAccessibilitySize
        return VStack(alignment: .leading, spacing: Space.xxs) {
            if large { heading }
            HStack(spacing: Space.xs) {
                if !large { heading }
                Text(String(
                    localized: "\(rows.filter { $0.done }.count) of \(rows.count) done",
                    comment: "Home first steps: how many steps are done, of how many"))
                    .textRole(.footnote).foregroundStyle(Tone.tertiary).tabularNumbers()
                Spacer(minLength: Space.xs)
                Button(String(localized: "Hide", comment: "Home first steps: puts the card away for good")) { hidden = true }
                    .textRole(.footnote).foregroundStyle(Tone.secondary)
                    .frame(minHeight: Metric.hit).contentShape(Rectangle())
                    .accessibilityIdentifier("home.firstSteps.hide")
            }
        }
    }

    @ViewBuilder private func stepRow(_ row: FirstStepRow) -> some View {
        let label = HStack(spacing: Space.s) {
            Symbol(name: row.done ? "checkmark.circle.fill" : "circle.dashed", context: .tool)
                .foregroundStyle(row.done ? Tone.action : Tone.tertiary).accessibilityHidden(true)
            Text(row.title).textRole(.body).foregroundStyle(row.done ? Tone.secondary : Tone.text)
            Spacer(minLength: Space.xs)
            if !row.done {
                Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.tertiary)
            }
        }
        .padding(.horizontal, Space.m).padding(.vertical, Space.xs)
        .frame(minHeight: Metric.hit).contentShape(Rectangle())
        if row.done {
            label.accessibilityElement(children: .ignore)
                .accessibilityLabel([row.title, String(localized: "Done", comment: "Home first steps: a step that is done")].joined(separator: ", "))
                .accessibilityIdentifier("home.firstSteps.\(row.id)")
        } else {
            Button { open(row.id) } label: { label }
                .buttonStyle(.plain)
                .accessibilityIdentifier("home.firstSteps.\(row.id)")
        }
    }

    private func open(_ id: String) {
        let start: SettingsStart? = switch id {
        case "name": SettingsStart(path: [.profile], query: "", editsFirstSchedule: false, connectApps: .closed)
        case "passwords": SettingsStart(path: settingsTrail(.vault), query: "", editsFirstSchedule: false, connectApps: .closed)
        case "imessage": SettingsStart(path: [.channels], query: "", editsFirstSchedule: false, connectApps: .closed)
        case "phone": SettingsStart(path: [.mac], query: "", editsFirstSchedule: false, connectApps: .closed)
        case "apps": SettingsStart(path: [], query: "", editsFirstSchedule: false, connectApps: .list)
        default: nil
        }
        if let start { openSettings(start) } else { openChat() }
    }
}
