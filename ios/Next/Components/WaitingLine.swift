import DotEngine
import SwiftUI

/// One thing the chat waits on (item 4413): a command left to run in the background, or the check of a `wait_until` at
/// work.
struct WaitItem: Identifiable, Equatable, Sendable {
    enum Kind: Equatable, Sendable {
        /// A background command, by its terminal session.
        case command(session: String)
        /// A run's wait; `run` is the one whose wait Stop ends, `nil` for a wait nobody can end from here.
        case check(run: String?)
    }

    /// Its own for as long as it lasts: a session's id begins again with the daemon, so its start is part of it.
    let id: String
    let kind: Kind
    /// On what, in a few words; `nil` for a wait that names nothing.
    let title: String?
    let command: String
    /// What else the wait was asked, one argument a line.
    let rest: String
    /// `nil` where the phone does not know it.
    let startedAt: Date?

    var canStop: Bool { kind != .check(run: nil) }
}

/// What the chat waits on: the wait of the run at work first, then the commands left in the background, the first begun
/// first. Helpers have rows of their own and a loop waits on nothing. Pure.
func waitItems(check: WaitItem?, background: [BackgroundWork]) -> [WaitItem] {
    let commands: [WaitItem] = background.filter { $0.kind == "command" }.sorted { $0.startedAt < $1.startedAt }.map { work in
        WaitItem(
            id: "\(work.id)@\(work.startedAt)", kind: .command(session: work.id), title: work.title, command: work.command ?? work.title,
            rest: "", startedAt: Date(timeIntervalSince1970: work.startedAt))
    }
    return (check.map { [$0] } ?? []) + commands
}

/// The wait `step` of `run` as an item, from the call the chat holds of it. Pure.
func waitCheck(_ step: HelperStep, run: String, canEnd: Bool, asked: WaitAsked?) -> WaitItem {
    WaitItem(
        id: asked?.call ?? run, kind: .check(run: canEnd ? run : nil), title: waitedOn(step), command: asked?.command ?? "",
        rest: asked?.rest ?? "", startedAt: nil)
}

/// The line's words: on what, for one thing; how many of each, for more. Pure.
func waitingHeadline(_ items: [WaitItem]) -> String {
    if items.count == 1, let only = items.first {
        return only.title.map(waitingOn) ?? String(localized: "Waiting for a condition", comment: "Tool row: a wait_until step at work")
    }
    let commands: Int = items.count { if case .command = $0.kind { true } else { false } }
    if commands == items.count {
        return String(localized: "Waiting on \(commands) commands", comment: "Waiting line: the argument is how many background commands run, two or more")
    }
    return commands == 1
        ? String(localized: "Waiting on 1 command and 1 check", comment: "Waiting line: one background command runs and the run waits for a condition")
        : String(localized: "Waiting on \(commands) commands and 1 check", comment: "Waiting line: several background commands run and the run waits for a condition; the argument is how many commands")
}

/// One quiet line at the chat's end while it waits on something, whether or not a run works (items 1909 and 4413, the
/// owner's pictures of 2026-12-29): the terminal's mark, on what, **Details** and **Stop**. Details, or a tap on the
/// words, opens a card for each thing under the line, hung from it: its words, since when, and the command in colour.
/// Stop ends all of it: a command is closed, and a `wait_until` comes back as held while its run goes on. With more than
/// one thing each has a Stop of its own. Opening calls `reveal`, so the stream brings the cards above the composer (item
/// 3569).
struct WaitingLine: View {
    let items: [WaitItem]
    let thread: String
    /// Whether the line starts open (the debug scenes, item 3569).
    let startsOpen: Bool
    let reveal: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @AppStorage(PrefKey.terminalFontSize) private var terminalSize: Double = 0
    @State private var open: Bool
    /// The debug scene's opening reveal runs once, not again when the row comes back into view.
    @State private var revealedAtStart: Bool = false
    /// The things whose Stop the owner pressed; one leaves the line when the Mac says it ended.
    @State private var stopping: Set<String> = []
    /// Why the Mac refused to stop a thing (its id), said while that thing is still waited on.
    @State private var refused: (item: String, words: String)?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    init(items: [WaitItem], thread: String, startsOpen: Bool, reveal: @escaping () -> Void) {
        self.items = items
        self.thread = thread
        self.startsOpen = startsOpen
        self.reveal = reveal
        _open = State(initialValue: startsOpen)
    }

    var body: some View {
        let large: Bool = dynamicTypeSize.isAccessibilitySize
        let layout: AnyLayout = large
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 0)) : AnyLayout(HStackLayout(alignment: .center, spacing: Space.xs))
        VStack(alignment: .leading, spacing: 0) {
            layout {
                words(large: large)
                HStack(alignment: .center, spacing: Space.xs) { actions }
            }
            .frame(minHeight: Metric.hit)
            if open {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(items) { item in
                        card(item).background(alignment: .leading) { WaitBranch(last: item.id == items.last?.id).iconSlot() }
                    }
                }
                .padding(.bottom, Space.xs)
                .transition(.opacity)
            }
            if let refused, items.contains(where: { $0.id == refused.item }) {
                Text(refused.words).textRole(.footnote).foregroundStyle(Tone.failure)
                    .fixedSize(horizontal: false, vertical: true)
                    .iconSlotIndent()
                    .accessibilityIdentifier("waiting.failure")
            }
        }
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
        .onAppear {
            guard startsOpen, !revealedAtStart else { return }
            revealedAtStart = true
            reveal()
        }
    }

    private func toggle() {
        open.toggle()
        if open { reveal() }
    }

    private func words(large: Bool) -> some View {
        let headline: String = waitingHeadline(items)
        let names: String = items.count > 1 ? items.compactMap(\.title).map { middleCut($0.split(whereSeparator: \.isNewline).joined(separator: " "), 60) }.joined(separator: ", ") : ""
        return Button(action: toggle) {
            HStack(spacing: Space.xs) {
                Symbol(name: "apple.terminal", context: .tool).foregroundStyle(Tone.tertiary).iconSlot()
                (Text(headline).foregroundStyle(Tone.secondary) + Text(verbatim: names.isEmpty ? "" : "  " + names).foregroundStyle(Tone.tertiary))
                    .textRole(.footnote)
                    .lineLimit(large ? (names.isEmpty ? nil : 4) : names.isEmpty ? 2 : 1).truncationMode(.tail)
                    .fixedSize(horizontal: false, vertical: large)
                    .multilineTextAlignment(.leading)
                Spacer(minLength: 0)
            }
            .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .haptic(.selection, trigger: open)
        .accessibilityLabel(names.isEmpty ? headline : headline + ", " + names)
        .accessibilityValue(
            open
                ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure")
                : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
        .accessibilityHint(
            open
                ? String(localized: "Hides what it waits for", comment: "VoiceOver hint of the waiting line: a tap folds what the wait was asked back")
                : String(localized: "Shows what it waits for", comment: "VoiceOver hint of the waiting line: a tap opens what the wait was asked under it"))
        .accessibilityIdentifier("waiting.line")
    }

    @ViewBuilder private var actions: some View {
        let stoppable: [WaitItem] = items.filter(\.canStop)
        Button(
            open
                ? String(localized: "Hide", comment: "Waiting line: folds the commands it waits on back")
                : String(localized: "Details", comment: "Waiting line: opens the commands it waits on under it"),
            action: toggle
        )
        .buttonStyle(PlainRowButtonStyle())
        .accessibilityIdentifier("waiting.details")
        if !stoppable.isEmpty {
            let ends: Bool = stoppable.allSatisfy { stopping.contains($0.id) }
            Button { stop(stoppable) } label: {
                Text(
                    ends
                        ? String(localized: "Stopping…", comment: "Helper state: the owner pressed Stop, the helper has not ended yet")
                        : String(localized: "Stop", comment: "Waiting line: ends what the chat waits on")
                )
                .foregroundStyle(Tone.secondary)
            }
            .buttonStyle(PlainRowButtonStyle())
            .disabled(ends)
            .accessibilityIdentifier("waiting.end")
        }
    }

    private func card(_ item: WaitItem) -> some View {
        let name: String = title(of: item)
        return VStack(alignment: .leading, spacing: Space.xs) {
            HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                Text(name).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.secondary)
                    .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1).truncationMode(.tail)
                Spacer(minLength: Space.xs)
                Text(
                    stopping.contains(item.id)
                        ? String(localized: "Stopping…", comment: "Helper state: the owner pressed Stop, the helper has not ended yet")
                        : String(localized: "Running", comment: "This Mac: Tailscale runs")
                )
                .textRole(.footnote).foregroundStyle(Tone.tertiary).fixedSize()
                if let startedAt = item.startedAt { HelperClock(start: startedAt, end: nil) }
            }
            HStack(alignment: .top, spacing: 0) {
                AskedCard(asked: item.command, isCommand: true, said: item.rest, points: terminalSize)
                if items.count > 1, item.canStop {
                    RowStop(name: name, identifier: "waiting.endOne") { stop([item]) }.disabled(stopping.contains(item.id))
                }
            }
        }
        .padding(.vertical, Space.xs)
        .iconSlotIndent()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("waiting.card")
    }

    /// A thing's name over its card; a command its model gave no words for is not said twice.
    private func title(of item: WaitItem) -> String {
        if let title = item.title, title != item.command { return title }
        return item.command.isEmpty
            ? String(localized: "Waiting for a condition", comment: "Tool row: a wait_until step at work")
            : String(localized: "Command", comment: "Waiting line: over a command that has no words of its own")
    }

    private func stop(_ asked: [WaitItem]) {
        let these: [WaitItem] = asked.filter { !stopping.contains($0.id) }
        stopping.formUnion(these.map(\.id))
        refused = nil
        Task {
            for item in these {
                let outcome: Result<Void, SettingsFailureBox>
                switch item.kind {
                case .command(let session): outcome = await model.closeTerminal(thread: thread, session: session)
                case .check(let run?): outcome = await model.write { api throws(DaemonRequestError) in _ = try await api.endWait(run: run) }
                case .check(nil): continue
                }
                if case .failure(let box) = outcome {
                    stopping.remove(item.id)
                    refused = (item.id, failureWords(box.failure))
                }
            }
        }
    }
}

/// The line that hangs a card from the waiting line: down from it, a soft turn to the card's middle, and on to the next.
private struct WaitBranch: View {
    let last: Bool

    var body: some View {
        GeometryReader { room in
            Path { path in
                let x: CGFloat = room.size.width / 2
                let y: CGFloat = room.size.height / 2
                let turn: CGFloat = min(6, y)
                path.move(to: CGPoint(x: x, y: 0))
                path.addLine(to: CGPoint(x: x, y: y - turn))
                path.addQuadCurve(to: CGPoint(x: x + turn, y: y), control: CGPoint(x: x, y: y))
                path.addLine(to: CGPoint(x: room.size.width + Space.xs / 2, y: y))
                if !last {
                    path.move(to: CGPoint(x: x, y: y - turn))
                    path.addLine(to: CGPoint(x: x, y: room.size.height))
                }
            }
            .stroke(Tone.separator, lineWidth: 1)
        }
        .accessibilityHidden(true)
    }
}
