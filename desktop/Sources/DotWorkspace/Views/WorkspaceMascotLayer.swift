import DotEngine
import DotLook
import SwiftUI

struct WorkspaceMascotSpace: View {
    let place: WorkspaceMascotPlacement
    let input: WorkspaceMascotInput

    var body: some View {
        Color.clear.frame(height: place.reservedHeight)
            .background { WorkspaceMascotFrameProbe(frame: .place(place), input: input) }
            .accessibilityHidden(true)
    }
}

extension WorkspaceMascotPlacement {
    var size: CGFloat {
        switch self {
        case .sidebar: 80
        case .emptyChat: 108
        case .activeChat: 40
        }
    }

    var reservedHeight: CGFloat {
        switch self {
        case .sidebar: 104
        case .emptyChat: 142
        case .activeChat: 58
        }
    }

    var safeInset: CGFloat { self == .sidebar ? 14 : 0 }
}

func workspaceMascotClip(_ state: DotEngine.MascotState) -> MascotClip {
    switch state {
    case .idle: .idle
    case .thinking: .thinking
    case .searching: .searching
    case .browserUse: .browserUse
    case .desktopAct: .desktopAct
    case .writing: .writing
    case .creating: .creating
    case .voiceLive: .voiceLive
    case .askRisky: .askRisky
    case .scheduleRun: .scheduleRun
    case .sleeping: .sleeping
    case .memorySaving: .memorySaving
    case .completed: .completed
    case .goalAchieved: .goalAchieved
    case .blocked: .blocked
    }
}

private struct WorkspaceMascotPlay: Equatable {
    let state: DotEngine.MascotState
    let id: String
}

/// This overlay never moves a player between subtrees. Only its measured center and size change.
struct WorkspaceMascotLayer: View {
    let place: WorkspaceMascotPlacement?
    let input: WorkspaceMascotInput
    let transport: Transport

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.locale) private var locale
    @State private var lastPose: WorkspaceMascotPose?
    @State private var playback = WorkspaceMascotPlayback()
    @State private var shown = WorkspaceMascotPlay(state: .idle, id: "idle")
    @State private var shownSince = Date.now

    private var target: WorkspaceMascotPlay {
        let reaction = playback.reactions.next
        let cue = input.cue
        let state = mascotState(for: MascotSignal(
            isConnected: !workspaceMascotIsOffline(transport), isVoiceActive: cue?.voice == true,
            hasPendingApproval: cue?.approval == true,
            interactiveWork: cue?.interactiveWork, hasScheduledRun: cue?.hasScheduledRun == true,
            scheduledWork: cue?.scheduledWork, streamedCharacters: cue?.written ?? 0, reaction: reaction))
        return WorkspaceMascotPlay(state: state, id: mascotPlayID(state: state, reaction: reaction))
    }

    var body: some View {
        let pose = input.pose(for: place)
        // Keep the previous pose visible during a column handoff until the new host reports.
        let displayed = pose ?? lastPose
        let requested = target
        Group {
            if place != nil, let displayed {
                // Leaving the window's visible layout releases the layer's player lease. DotLook pauses on
                // the last release and keeps the player's position for the same play when it appears again.
                MascotView(
                    state: workspaceMascotClip(shown.state), playID: shown.id, size: displayed.place.size,
                    safeInset: displayed.place.safeInset, onClipEnd: { playback.ended($0) })
                    .position(displayed.center)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(Text(verbatim: "Dot"))
                    .accessibilityValue(Text(verbatim: workspaceMascotAccessibilityValue(
                        shown.state, in: locale, bundle: .main)))
                    .accessibilityRespondsToUserInteraction(false)
                    .transition(.identity)
            }
        }
        .animation(reduceMotion ? nil : .easeInOut(duration: 0.22), value: displayed?.place)
        .onChange(of: pose, initial: true) { _, next in
            if let next { lastPose = next }
        }
        // A hidden mascot ends no clip, so it observes nothing: its reactions would queue and play late once it is
        // shown again. Hiding leaves the thread (dropping what was queued); showing observes the cue afresh, so the
        // run it sees then is the starting point and not a reaction.
        .onChange(of: place) { _, next in
            if next == nil {
                lastPose = nil
                playback.observe(nil)
            } else {
                playback.observe(input.cue)
            }
        }
        .onChange(of: input.cue, initial: true) { _, next in
            if place != nil { playback.observe(next) }
        }
        .task(id: requested) { await display(requested) }
    }

    private func display(_ next: WorkspaceMascotPlay) async {
        let decision = MascotDwell.next(
            displayedPlayID: shown.id, shownSince: shownSince, target: next.state, targetPlayID: next.id, now: .now)
        if case .holdUntil(let date) = decision {
            do {
                try await Task.sleep(for: .seconds(max(0, date.timeIntervalSinceNow)))
            } catch {
                return
            }
        }
        guard !Task.isCancelled, shown != next else { return }
        shown = next
        shownSince = .now
        playback.shown(next.id)
    }
}

struct WorkspaceIconLabel: View {
    let title: LocalizedStringKey
    let icon: DotIcon

    init(_ title: LocalizedStringKey, _ icon: DotIcon) {
        self.title = title
        self.icon = icon
    }

    var body: some View {
        Label { Text(title) } icon: { icon.view(size: 16) }
    }
}
