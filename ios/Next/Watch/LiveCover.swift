import DotEngine
import SwiftUI

// A run's live picture opened from a profile's Computer row (items 1963 and 4203). It follows the chat as the chat's
// own screen does (`LiveFollowModifier`): a finished run is not live, a new one takes its place, what the run waits to be
// told is over the picture until it is answered, and nothing is read while the app is away.

/// A chat's run as it was when its live picture was opened from a profile.
struct LiveCover: Identifiable {
    let thread: String
    let follow: LiveFollow
    let facts: LiveRunFacts
    var id: String { thread }
}

/// The run's live screen with Take over, reading the picture while it shows.
struct LiveCoverScreen: View {
    let thread: String
    /// Shows the Mac once this cover has gone: the page of a human check the owner is about to pass (item 4080).
    let showMac: () -> Void
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    @State private var follow: LiveFollow
    @State private var facts: LiveRunFacts

    init(cover: LiveCover, showMac: @escaping () -> Void, close: @escaping () -> Void) {
        thread = cover.thread
        self.showMac = showMac
        self.close = close
        _follow = State(initialValue: cover.follow)
        _facts = State(initialValue: cover.facts)
    }

    var body: some View {
        let current: LiveRunFacts? = liveRunFacts(model.chat(thread), chosen: nil)
        RunLiveScreen(follow: follow, facts: facts, menu: [], asks: asks, close: close)
            // The chat is held open, so that its runs and its asks keep coming while this covers the profile.
            .onAppear {
                model.open(thread)
                read()
            }
            .onDisappear {
                follow.stop()
                model.close(thread)
            }
            .onChange(of: current, initial: true) { _, now in adopt(now) }
            .onChange(of: scenePhase) { _, _ in read() }
    }

    private func adopt(_ now: LiveRunFacts?) {
        if let now {
            if follow.run != now.run || follow.surface != now.surface {
                follow.stop()
                follow = LiveFollow(run: now.run, surface: now.surface)
            }
            facts = now
        } else if facts.active {
            facts = facts.ended
        }
        follow.control.follow(now?.hold ?? .free, active: now != nil)
        read()
    }

    /// Reads the picture while the app is on screen and the run is at work.
    private func read() {
        if scenePhase == .active && facts.active, let api = model.settingsAPI {
            follow.start(api: api)
        } else {
            follow.stop()
        }
    }

    /// The chat's asks for the banner over the picture, answered as the chat answers them.
    private var asks: LiveAsks? {
        guard let view = model.chat(thread)?.view else { return nil }
        let bot: String? = view.thread.agentId.flatMap { id in model.agents.first { $0.record.id == id }?.record.name }
        return LiveAsks(
            entries: dockEntries(
                asks: view.asks, chatRuns: Set(ownRuns(of: view).map(\.id)), outbox: model.outbox, online: model.online,
                local: model.askPhases, shown: [], decided: [:], answeredHere: model.answeredHere),
            actor: bot ?? String(localized: "Dot", comment: "The assistant's name in a chat's subtitle"),
            actions: AskDockActions(
                decide: { ask, approve, note, remember in model.decide(ask, approve: approve, note: note, remember: remember, thread: thread) },
                answer: { ask, note, files in model.answer(ask, note: note, files: files, thread: thread) },
                allowPayment: { ask in model.approvePayment(ask, allowing: true) },
                openSite: { ask in model.openSite(ask) },
                openCheck: { ask in
                    model.decide(ask, approve: true, note: "", remember: false, thread: thread)
                    showMac()
                },
                giveSecret: { ask, value, keep in model.giveSecret(ask, value: value, keep: keep) },
                giveSecrets: { ask, answers, keep in model.giveSecrets(ask, answers: answers, keep: keep) },
                showed: { _ in }, dismiss: { _ in }, stop: nil))
    }
}
